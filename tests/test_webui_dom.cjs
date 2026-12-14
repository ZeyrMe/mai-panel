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
  window.setTimeout = (handler, delay) => timers.set(delay, handler);
  window.maibot = {
    ready: Promise.resolve(),
    async query(name, args) {
      if (name === "overview") {
        const modules = Object.fromEntries(Object.entries(data).map(([key, value]) => [key, {
          data: value, installed: true, ok: true, latency_ms: 10,
        }]));
        return { generated_at: 1800000000, enabled: true, modules, links: {} };
      }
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
