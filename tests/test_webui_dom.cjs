const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

const html = readFileSync(join(__dirname, "../webui/panel.html"), "utf8");
const settle = () => new Promise(resolve => setImmediate(resolve));

async function panel(context, data, handlers = {}) {
  const { window } = new JSDOM(html, { runScripts: "outside-only" });
  context.after(() => window.close());
  const { document } = window;
  const select = selector => document.querySelector(selector);
  const timers = new Map();
  window.setTimeout = (handler, delay) => {
    timers.set(delay, () => { timers.delete(delay); handler(); });
    return delay;
  };
  window.clearTimeout = (timer) => timers.delete(timer);
  window.maibot = {
    ready: Promise.resolve(),
    async query(name, args) {
      if (name === "overview") {
        const modules = Object.fromEntries(Object.entries(data).map(([key, value]) => [key, {
          data: value, installed: true, ok: true, latency_ms: 10,
        }]));
        const response = { generated_at: 1800000000, enabled: true, modules, links: {} };
        return handlers.overview ? handlers.overview(response) : response;
      }
      if (name === "calendar_targets" && !handlers[name]) return { targets: [] };
      return handlers[name](args);
    },
    async action(name, args) {
      return handlers[name](args);
    },
  };
  window.eval(select("script").textContent);
  await settle();
  const change = (selector, value, event = "input") => {
    const item = select(selector);
    item.value = value;
    item.dispatchEvent(new window.Event(event, { bubbles: true }));
    return item;
  };
  const key = (key, shiftKey = false) => document.activeElement.dispatchEvent(
    new window.KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true }),
  );
  return { select, document, timers, change, key };
}

async function panelWithOutage(context, data, handlers = {}) {
  let unavailable;
  const view = await panel(context, data, {
    ...handlers,
    overview(response) {
      if (unavailable) response.modules[unavailable] = { installed: true, ok: false, error: "快照超时", data: null };
      return response;
    },
  });
  async function refresh(failedModule) {
    const poll = view.timers.get(unavailable ? 5000 : 3000);
    unavailable = failedModule;
    if (poll) poll();
    else view.select("[data-refresh]").click();
    await settle();
  }
  return { ...view, refresh };
}

test("polling, validation, conflict checks and notifications preserve edits and focus", async context => {
  const { document, select, change, key, timers } = await panel(context, {
    calendar: { ready: true, today: "2026-12-15" },
    insights: { ready: true, jobs: { collect_now: true } },
  }, {
    check_conflict: () => ({ ok: true }),
    calendar_add_todo: () => { throw new Error("保存失败"); },
  });
  const opener = select('[data-open-modal="cal-add"]');
  opener.click();
  assert.equal(select("#mp-page").inert, true);
  assert.equal(document.activeElement, select("#mp-todo-type"));
  const text = change("#mp-todo-text", "保留这个待办");
  change("#mp-todo-repeat", "weekly", "change");
  change("#mp-todo-count", "6");
  text.focus();
  text.setSelectionRange(2, 4);
  timers.get(3000)();
  await settle();
  select("[data-check-conflict]").click();
  await settle();
  assert.match(select("#mp-dialogs").textContent, /暂未发现刚性冲突/);
  assert.equal(select("#mp-todo-repeat").value, "weekly");
  assert.equal(select("#mp-todo-count").value, "6");
  assert.equal(select("#mp-todo-count").disabled, false);
  select('[data-submit-modal="cal-add"]').click();
  await settle();
  assert.equal(select('[aria-live="polite"]').textContent, "保存失败");
  timers.get(3400)();
  assert.equal(select("#mp-status").textContent, "");
  assert.equal(select("#mp-todo-text"), text);
  assert.equal(text.value, "保留这个待办");
  assert.equal(document.activeElement, text);
  assert.equal(text.selectionStart, 2);
  assert.equal(text.selectionEnd, 4);
  const first = select("[data-close-modal]");
  const last = select('[data-submit-modal="cal-add"]');
  first.focus();
  key("Tab", true);
  assert.equal(document.activeElement, last);
  key("Tab");
  assert.equal(document.activeElement, first);
  key("Escape");
  assert.equal(select("#mp-page").inert, false);
  assert.equal(document.activeElement, opener);
  assert.equal(select('[role="dialog"]'), null);
});

test("health details render safely and calendar export offers selectable fallback", async context => {
  const { select, key } = await panel(context, {
    calendar: { ready: true, today: "2026-12-15" },
    extract: { circuits: [{ source: "<source>", failures: 3, remaining_seconds: 30 }], pending_ingest: 2 },
    insights: { ready: true, counts: { share_failures: 5, summary_failures: 3, pending_settlements: 1 } },
    circle: { frequency_errors: { sample: "读回失败" } },
  }, {
    calendar_export_ical: () => ({ filename: "mai-calendar.ics", count: 1, content: "BEGIN:VCALENDAR\r\nEND:VCALENDAR" }),
  });
  assert.match(select("#mp-head").textContent, /上次刷新/);
  select('[data-open-modal="modules"]').click();
  const dialog = select('[role="dialog"]');
  assert.match(dialog.textContent, /分享失败 5 · 总结失败 3/);
  assert.match(dialog.textContent, /读回失败/);
  assert.match(dialog.textContent, /<source>/);
  assert.equal(dialog.querySelector("source"), null);
  key("Escape");
  select('[data-open-modal="cal-export"]').click();
  await settle();
  select('[data-submit-modal="ical-select"]').click();
  const exported = select("#mp-ical");
  assert.equal(exported.selectionEnd, exported.value.length);
  assert.match(exported.value, /BEGIN:VCALENDAR/);
});

test("schedule edits retain the other block settings", async context => {
  let saved;
  const block = { title: "午饭", start: "11:00", end: "12:00", flexibility: "soft", reply_weight: 0.73, negotiable: false, max_shift_minutes: 0 };
  const week = { weekdays: [block], weekend: [], overrides: { "1": [{ ...block }] } };
  const { select, change } = await panel(context, {
    day: { enabled: false, week_template: week, available_presets: { worker: week } },
  }, {
    day_save_schedule: args => { saved = JSON.parse(args.week_template_json); return { ok: true }; },
  });
  select('[data-open-modal="day-schedule"]').click();
  change('[data-sched-field="title"]', "午餐");
  select('[data-sched-tab="weekend"]').click();
  select('[data-submit-modal="day-schedule-save"]').click();
  await settle();
  assert.deepEqual(saved.weekdays[0], { ...block, title: "午餐" });
  assert.deepEqual(saved.overrides, week.overrides);
});

test("schedule polling keeps the active selection and never reuses edits in other blocks", async context => {
  const block = { title: "午饭", start: "11:00", end: "12:00" };
  const week = { weekdays: [block, { ...block, title: "午休" }], weekend: [{ ...block, title: "聚餐" }] };
  const { select, change, timers, document } = await panel(context, {
    day: { enabled: false, week_template: week, available_presets: { worker: week } },
    insights: { jobs: { refresh: true } },
  });
  select('[data-open-modal="day-schedule"]').click();
  const field = '[data-sched-field="title"]';
  const title = change(field, "午餐和咖啡");
  title.focus();
  title.setSelectionRange(2, 4);
  timers.get(3000)();
  await settle();
  assert.equal(select(field), title);
  assert.equal(document.activeElement, title);
  assert.deepEqual([title.selectionStart, title.selectionEnd], [2, 4]);
  select('[data-sched-tab="weekend"]').click();
  assert.equal(select(field).value, "聚餐");
  select('[data-sched-tab="weekdays"]').click();
  assert.equal(select(field).value, "午餐和咖啡");
  select('[data-sched-del="0"]').click();
  assert.equal(select(field).value, "午休");
});

test("failed group scope changes roll back and failed polls back off and resume", async context => {
  let fail = false;
  const { select, change, timers } = await panel(context, { insights: { jobs: { refresh: true } } }, {
    overview: response => {
      if (fail) throw new Error("模拟超时");
      response.links.group_roles = [{ platform: "qq", group_id: "9", modules: { insights: "仅可查询" }, scope_rules: { insights: "include" } }];
      return response;
    },
    group_set_role: () => { throw new Error("保存失败"); },
  });
  select('[data-open-modal="group-roles"]').click();
  change("[data-group-scope]", "exclude", "change");
  await settle();
  assert.equal(select("[data-group-scope]").value, "include");
  assert.equal(select("[data-group-scope]").disabled, false);
  fail = true;
  for (const delay of [3000, 5000, 10000, 20000]) {
    timers.get(delay)();
    await settle();
  }
  fail = false;
  timers.get(30000)();
  await settle();
  assert.equal(timers.has(3000), true);
  assert.equal(select("[data-group-scope]").value, "include");
});

test("calendar reminders require a selected stream and accept natural times", async context => {
  let saved;
  const { select, change } = await panel(context, { calendar: { ready: true, today: "2026-12-15" } }, {
    calendar_targets: () => ({ targets: [{ stream_id: "private", label: "私聊 <朋友>", user_id: "9" }] }),
    calendar_add_todo: args => { saved = args; return { ok: true }; },
  });
  select('[data-open-modal="cal-add"]').click();
  await settle();
  assert.equal(select("#mp-todo-stream").value, "");
  assert.match(select("#mp-todo-delivery").textContent, /不自动提醒/);
  assert.match(select("#mp-todo-stream").textContent, /<朋友>/);
  change("#mp-todo-stream", "private", "change");
  assert.match(select("#mp-todo-delivery").textContent, /开关状态未确认/);
  change("#mp-todo-target", "other");
  select("#mp-todo-natural").click();
  assert.equal(select("#mp-todo-start").type, "text");
  change("#mp-todo-start", "明天 晚上8点");
  select('[data-submit-modal="cal-add"]').click();
  await settle();
  assert.equal(saved, undefined);
  assert.match(select("#mp-status").textContent, /私聊/);
  change("#mp-todo-target", "9");
  select('[data-submit-modal="cal-add"]').click();
  await settle();
  assert.equal(saved.start, "明天 晚上8点");
  assert.equal(saved.stream_id, "private");
  assert.match(select("#mp-status").textContent, /已保存.*开关状态未确认/);
});

test("disabled native reminders still save the binding without promising a send", async context => {
  let saved;
  const { select, change } = await panel(context, {
    calendar: { ready: true, today: "2026-12-15", native_reminder_enabled: false },
  }, {
    calendar_targets: () => ({ targets: [{ stream_id: "group", label: "群聊", user_id: "" }] }),
    calendar_add_todo: args => { saved = args; return { ok: true }; },
  });
  select('[data-open-modal="cal-add"]').click();
  await settle();
  change("#mp-todo-text", "准备材料");
  change("#mp-todo-stream", "group", "change");
  assert.match(select("#mp-todo-delivery").textContent, /插件主动发提醒.*已关闭.*仅记录.*聊天时提及.*全群可见/);
  select('[data-submit-modal="cal-add"]').click();
  await settle();
  assert.equal(saved.stream_id, "group");
  assert.match(select("#mp-status").textContent, /已保存.*已关闭.*不自动提醒/);
});

test("only a boolean true enables conditional reminder hints across refreshes", async context => {
  const calendar = { ready: true, today: "2026-12-15", native_reminder_enabled: true };
  const { select, change, timers } = await panel(context, {
    calendar, insights: { jobs: { refresh: true } },
  }, {
    calendar_targets: () => ({ targets: [
      { stream_id: "group", label: "群聊", user_id: "" },
      { stream_id: "private", label: "私聊", user_id: "9" },
    ] }),
    calendar_add_todo: () => ({ ok: true }),
  });
  select('[data-open-modal="cal-add"]').click();
  await settle();
  const hint = () => select("#mp-todo-delivery").textContent;
  change("#mp-todo-stream", "group", "change");
  assert.match(hint(), /已开启.*尝试发送.*生效范围.*补发时限.*全群可见/);
  change("#mp-todo-stream", "private", "change");
  assert.match(hint(), /尝试发送.*仅对所选用户可见.*须与该用户一致/);
  change("#mp-todo-type", "care_note", "change");
  assert.match(hint(), /日常关心.*不自动提醒/);
  change("#mp-todo-type", "self", "change");
  change("#mp-todo-start", "");
  assert.match(hint(), /没有开始时间.*不自动提醒/);
  change("#mp-todo-start", "2026-12-17T08:30");
  for (const value of ["true", "false", 1, null, false, true]) {
    calendar.native_reminder_enabled = value;
    timers.get(3000)();
    await settle();
    assert.equal(select("#mp-todo-stream").value, "private");
    assert.match(hint(), value === true ? /尝试发送/ : value === false ? /已关闭/ : /状态未确认/);
  }
  select('[data-submit-modal="cal-add"]').click();
  await settle();
  assert.match(select("#mp-status").textContent, /已保存.*尝试发送/);
});

for (const custom of [false, true]) {
  test(`relation tags survive an outage and dictionary changes (custom=${custom})`, async context => {
    const initial = custom ? ["老熟人", "自定义<伙伴>"] : ["老熟人"];
    const circle = {
      people: [{ platform: "qq", user_id: "99", source: "runtime", tags: initial }],
      tags: [{ tag: "老熟人" }, { tag: "同行Bot" }],
    };
    let saved;
    const { select, change, document, refresh } = await panelWithOutage(context, {
      circle, insights: { jobs: { refresh: true } },
    }, {
      circle_upsert_person: args => { saved = args; return { ok: true }; },
    });
    select("[data-open-person]").click();
    const selected = () => Array.from(document.querySelectorAll('[name="mp-p-tag"]:checked'), item => item.value);
    assert.deepEqual(selected(), initial);
    select('[value="同行Bot"]').click();
    const note = change("#mp-p-note", "保留备注");
    note.focus();
    note.setSelectionRange(1, 3);
    await refresh("circle");
    assert.match(select("#mp-dialogs").textContent, /快照超时/);
    assert.equal(document.activeElement, note);
    assert.deepEqual([note.selectionStart, note.selectionEnd], [1, 3]);
    const save = () => select('[data-submit-modal="circle-person"]');
    assert.equal(save().disabled, true);
    assert.equal(select("[data-delete-person]").disabled, true);
    save().click();
    await settle();
    assert.equal(saved, undefined);
    select('[value="老熟人"]').click();
    change("#mp-p-note", "补充备注");
    circle.tags = [{ tag: "老熟人" }, { tag: "新标签" }];
    await refresh();
    assert.doesNotMatch(select("#mp-dialogs").textContent, /快照超时/);
    assert.equal(select("#mp-p-note"), note);
    assert.equal(save().disabled, false);
    select('[value="新标签"]').click();
    save().click();
    await settle();
    assert.deepEqual(Array.from(saved.tags), [...initial.slice(1), "同行Bot", "新标签"]);
    assert.equal(saved.custom_note, "补充备注");
  });
}

test("custom tags can be kept or explicitly cleared, and never carry over to new people", async context => {
  const saved = [];
  const { select, change } = await panel(context, {
    circle: { people: [{ platform: "qq", user_id: "99", source: "runtime", tags: ["自定义"] }], tags: [] },
  }, {
    circle_upsert_person: args => { saved.push(Array.from(args.tags)); return { ok: true }; },
  });
  for (const clear of [false, true]) {
    select("[data-open-person]").click();
    change("#mp-p-note", "新备注");
    if (clear) select('[value="自定义"]').click();
    select('[data-submit-modal="circle-person"]').click();
    await settle();
  }
  select('[data-open-modal="circle-new"]').click();
  assert.equal(select('[name="mp-p-tag"]'), null);
  change("#mp-p-uid", "101");
  select('[data-submit-modal="circle-person"]').click();
  await settle();
  assert.deepEqual(saved, [["自定义"], [], []]);
});

for (const standalone of [false, true]) {
  test(`profile probe retains text and selection while unavailable (standalone=${standalone})`, async context => {
    const data = { profile: { entries: [{ disclosure: "public", key: "城市", value: "杭州" }] } };
    if (!standalone) data.insights = { jobs: { refresh: true } };
    let queried;
    const { select, change, document, refresh } = await panelWithOutage(context, data, {
      profile_probe: ({ topic }) => { queried = topic; return { probe: { policy: "试查完成" } }; },
    });
    if (!standalone) select('[data-open-modal="profile"]').click();
    const input = change("#mp-probe-input", "你是哪里人");
    input.focus();
    input.setSelectionRange(1, 3);
    await refresh("profile");
    assert.equal(document.activeElement, input);
    assert.deepEqual([input.selectionStart, input.selectionEnd], [1, 3]);
    assert.match(document.body.textContent, /快照超时/);
    assert.equal(select("[data-run-probe]").disabled, true);
    change("#mp-probe-input", "你住在哪个城市？");
    input.setSelectionRange(2, 5);
    data.profile.entries[0].value = "南京";
    await refresh();
    assert.equal(select("#mp-probe-input"), input);
    assert.equal(document.activeElement, input);
    assert.deepEqual([input.selectionStart, input.selectionEnd], [2, 5]);
    assert.match(select("#app").textContent, /南京/);
    select("[data-run-probe]").click();
    await settle();
    assert.equal(queried, "你住在哪个城市？");
    assert.match(select("#app").textContent, /试查完成/);
  });
}

for (const [owner, modal, add, field, submit] of [
  ["calendar", "cal-add", null, "#mp-todo-text", "cal-add"],
  ["calendar", "cal-holidays", "[data-cal-ev-new]", "#mp-ev-title", "cal-event-save"],
  ["insights", "ins-health", "[data-ins-feed-new]", "#mp-feed-id", "ins-feed-save"],
  ["day", "day-schedule", null, '[data-sched-field="title"]', "day-schedule-save"],
]) {
  test(`${modal} retains edits while its module is unavailable`, async context => {
    const week = { weekdays: [{ start: "10:00", end: "11:00", title: "出门" }], weekend: [] };
    const { select, change, refresh } = await panelWithOutage(context, {
      day: { enabled: false, week_template: week, available_presets: { worker: week } },
      calendar: { ready: true, today: "2026-12-15" },
      insights: { ready: true, jobs: { refresh: true } },
    });
    select(`[data-open-modal="${modal}"]`).click();
    await settle();
    if (add) select(add).click();
    const input = change(field, "第一次编辑");
    const save = () => select(`[data-submit-modal="${submit}"]`);
    await refresh(owner);
    assert.equal(save().disabled, true);
    assert.equal(select(field).value, "第一次编辑");
    if (owner === "day") assert.equal(select("#mp-sched-preset").options.length, 1);
    change(field, "第二次编辑");
    await refresh();
    assert.equal(select(field), input);
    assert.equal(select(field).value, "第二次编辑");
    assert.equal(save().disabled, false);
  });
}
