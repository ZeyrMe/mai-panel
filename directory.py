"""Host identity lookup and group scope projection for the authenticated panel."""

import asyncio
import time
from collections import Counter


def anchor(value, kind="group"):
    parts = str(value).split(":")
    if len(parts) == 1:
        return "qq", kind, parts[0]
    if len(parts) == 2:
        return "qq", parts[0], parts[1]
    return tuple(parts[:3])


class DirectoryMixin:
    async def reminder_targets(self):
        if not self.config.enabled:
            raise ValueError("麦麦生活台当前已停用")
        try:
            async with asyncio.timeout(self.config.module_timeout_seconds):
                rows = await self.ctx.chat.get_all_streams(platform="all_platforms")
        except Exception as exc:
            raise ValueError("暂时无法读取提醒会话，请稍后重试") from exc
        if isinstance(rows, dict) and rows.get("success"):
            rows = rows.get("streams")
        if not isinstance(rows, list):
            raise ValueError("宿主未返回有效的会话列表")
        entries = [
            (str(row.get("stream_id") or row.get("session_id") or ""), row)
            for row in rows
            if isinstance(row, dict)
        ]
        counts = Counter(key for key, _ in entries)
        targets = []
        for key, row in entries:
            if not key.strip() or key != key.strip() or len(key) > 256 or counts[key] != 1:
                continue
            platform = str(row.get("platform") or "").strip()
            group = str(row.get("group_id") or "").strip()
            user = "" if group else str(row.get("user_id") or "").strip()
            kind = "group" if group else "private"
            if (
                not platform
                or not (group or user)
                or row.get("chat_type", kind) != kind
                or row.get("is_group_session", bool(group)) != bool(group)
            ):
                continue
            name = row.get("group_name") if group else row.get("user_cardname") or row.get("user_nickname")
            account = f" · 账号 {row['account_id']}" if row.get("account_id") else ""
            label = f"{'群聊' if group else '私聊'} · {platform} · {name or ''}（{group or user}）{account}"
            targets.append({"stream_id": key, "user_id": user, "label": label})
        return sorted(targets, key=lambda target: target["label"])

    async def host_lookup(self, key, callback):
        if not hasattr(self, "directory_cache"):
            self.directory_cache = {}
        cached = self.directory_cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        value = None
        try:
            async with asyncio.timeout(self.config.module_timeout_seconds):
                value = await callback()
        except Exception:
            pass
        if len(self.directory_cache) >= 512:
            self.directory_cache.pop(next(iter(self.directory_cache)))
        self.directory_cache[key] = (time.monotonic() + (300 if value else 30), value)
        return value

    async def person_label(self, platform, user_id):
        async def lookup():
            response = await self.ctx.person.get_id(platform, user_id)
            person_id = (
                response.get("person_id")
                if isinstance(response, dict) and response.get("success")
                else response
                if isinstance(response, str)
                else ""
            )
            if not person_id:
                return None
            for field in ("person_name", "nickname"):
                result = await self.ctx.person.get_value(person_id, field)
                value = (
                    result.get("value")
                    if isinstance(result, dict) and result.get("success")
                    else result
                    if isinstance(result, str)
                    else ""
                )
                if value:
                    return str(value)
            return None

        return await self.host_lookup((platform, user_id), lookup)

    async def enrich_directory(self, modules, links):
        circle = modules.get("circle", {}).get("data") or {}
        profile = modules.get("profile", {}).get("data") or {}
        calendar = modules.get("calendar", {}).get("data") or {}
        people = circle.get("people", [])
        requests = {
            (str(row.get("platform") or "qq"), str(row["user_id"]))
            for row in people
            if row.get("user_id") and (not row.get("name") or row.get("name") == row.get("user_id"))
        }
        requests.update(
            (str(row.get("platform") or "qq"), str(row["target_user_id"]))
            for row in calendar.get("todos", [])
            if row.get("target_user_id")
        )
        requests.update(
            (str(row.get("platform") or "qq"), str(row["user_id"]))
            for row in profile.get("clarity", [])
            if row.get("user_id")
        )
        semaphore = asyncio.Semaphore(8)

        async def resolve(key):
            async with semaphore:
                return key, await self.person_label(*key)

        labels = {
            f"{row.get('platform') or 'qq'}:{row['user_id']}": row["name"]
            for row in people
            if row.get("user_id") and row.get("name") and row["name"] != row["user_id"]
        }
        for (platform, user_id), name in await asyncio.gather(
            *(resolve(key) for key in sorted(requests)[:100])
        ):
            if name:
                labels.setdefault(f"{platform}:{user_id}", name)
        links["person_labels"] = labels
        links["user_labels"].update(
            {key[3:]: value for key, value in labels.items() if key.startswith("qq:")}
        )
        for row in people:
            row["display_name"] = labels.get(
                f"{row.get('platform') or 'qq'}:{row['user_id']}", row.get("name") or row["user_id"]
            )
        groups = {}
        platforms = {"qq", *(str(row.get("platform") or "qq") for row in people)}
        for module in modules.values():
            mod_data = module.get("data") or {}
            scope = mod_data.get("scope_summary", {})
            for value in [*scope.get("groups", []), *scope.get("exclude", [])]:
                if not value.startswith("@"):
                    platform, kind, uid = anchor(value)
                    platforms.add(platform)
                    if kind == "group":
                        groups[(platform, uid)] = uid
            for raw_key in mod_data.get("scope_overrides") or {}:
                platform, kind, uid = anchor(raw_key)
                platforms.add(platform)
                if kind == "group":
                    groups[(platform, uid)] = uid
        insights = modules.get("insights", {}).get("data") or {}
        observed = {anchor(row["group"]) for row in insights.get("observe_groups", [])}
        observed.update(
            anchor(value if ":" not in value else value.replace(":", ":group:", 1))
            for value in insights.get("passive_observation_groups", [])
        )
        if insights.get("enabled") is False:
            observed.clear()
        day_observed = {
            (str(row.get("platform") or "qq"), "group", str(row["group_id"]))
            for row in (modules.get("day", {}).get("data") or {}).get("observation_groups", [])
            if row.get("group_id")
        }
        insights_targets = {anchor(row["chat"]) for row in insights.get("targets", []) if row.get("chat")}
        for row in insights.get("targets", []):
            platform, kind, uid = anchor(row["chat"])
            platforms.add(platform)
            if kind == "group":
                groups[(platform, uid)] = uid
        for platform, kind, uid in observed | day_observed:
            platforms.add(platform)
            groups[(platform, uid)] = uid
        sets = {row["name"]: row.get("members", []) for row in circle.get("group_sets", [])}
        for members in sets.values():
            for value in members:
                platform, kind, uid = anchor(value)
                platforms.add(platform)
                if kind == "group":
                    groups[(platform, uid)] = uid

        async def load_groups(platform):
            return await self.ctx.chat.get_group_streams(platform)

        for platform in sorted(platforms):
            result = await self.host_lookup(("groups", platform), lambda p=platform: load_groups(p))
            streams = result if isinstance(result, list) else (result or {}).get("streams", [])
            for row in streams:
                uid = str(row.get("group_id") or "")
                if uid:
                    groups[(platform, uid)] = str(row.get("group_name") or uid)
        matrix = []
        for (platform, uid), name in sorted(groups.items()):
            cells = {}
            scope_rules = {}
            group_key = (platform, "group", uid)
            override_key = f"{platform}:group:{uid}"
            for module, probe in modules.items():
                data = probe.get("data") or {}
                scope_overrides = data.get("scope_overrides") or {}
                scope_rules[module] = scope_overrides.get(override_key, "inherit")
                if not probe.get("ok"):
                    cells[module] = "不可用"
                    continue
                if module == "day" and (group_key in observed or group_key in day_observed):
                    cells[module] = "仅静音采集"
                    continue
                if module == "insights" and group_key in observed:
                    cells[module] = "观察采集"
                    continue
                if data.get("enabled") is False:
                    cells[module] = "未启用"
                    continue
                override_rule = scope_rules[module]
                if override_rule == "exclude":
                    cells[module] = "排除"
                    continue
                if override_rule == "include":
                    if module == "day":
                        cells[module] = "生活生效"
                    elif module == "insights":
                        cells[module] = "接收分享" if group_key in insights_targets else "仅可查询"
                    else:
                        cells[module] = "生效"
                    continue
                scope = data.get("scope_summary")
                if scope is None:
                    cells[module] = "范围未知"
                    continue

                def match(values):
                    hit, unresolved, user_rule = False, False, False
                    for value in values:
                        if value.startswith("@set:"):
                            members = sets.get(value[5:])
                            if members is None:
                                unresolved = True
                                continue
                        elif value.startswith("@tag:"):
                            user_rule = True
                            continue
                        else:
                            members = [value]
                        for member in members:
                            target = anchor(member)
                            user_rule |= target[1] == "user"
                            hit |= target == (platform, "group", uid)
                    return hit, unresolved, user_rule

                include, unknown, conditional = match(scope.get("groups", []))
                excluded, exclusion_unknown, exclusion_user = match(scope.get("exclude", []))
                mode = scope.get("mode", "all")
                if excluded or (mode == "blacklist" and include):
                    cells[module] = "排除"
                elif exclusion_unknown or unknown:
                    cells[module] = "引用待解析"
                elif conditional or exclusion_user or scope.get("users"):
                    cells[module] = "按成员条件"
                elif mode == "whitelist" and not include:
                    cells[module] = "排除"
                elif module == "day":
                    cells[module] = "生活生效"
                elif module == "insights":
                    cells[module] = "接收分享" if group_key in insights_targets else "仅可查询"
                else:
                    cells[module] = "生效"
            matrix.append(
                {
                    "platform": platform,
                    "group_id": uid,
                    "name": name,
                    "input": "观察采集" if group_key in (observed | day_observed) else "普通会话",
                    "modules": cells,
                    "scope_rules": scope_rules,
                    "day_observed": group_key in day_observed,
                    "insights_observed": group_key in observed,
                    "insights_shared": group_key in insights_targets,
                }
            )
        links["group_roles"] = matrix
