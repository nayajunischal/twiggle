import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { newOrder, openOrders } from "../orders.js";

const ticket = { name: "  Bee  ", drink: "Latte", style: "Iced" };

test("validates a ticket before writing to SQLite", () => {
  for (const edit of [{ name: " " }, { drink: "Cider" }, { note: "x".repeat(81) }, { id: 17 }]) {
    assert.equal(newOrder.safeParse({ ...ticket, ...edit }).success, false);
  }
  assert.equal(newOrder.parse(ticket).name, "Bee");
});

test("rejects stale edits and preserves ready tickets across restarts", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "finch-"));
  t.after(() => rmSync(dir, { recursive: true }));
  const file = join(dir, "orders.sqlite");
  const db = openOrders(file);
  const order = db.add(newOrder.parse(ticket));
  const ready = db.change(order.id, { status: "ready", version: 0 });
  assert.equal(db.change(order.id, { status: "queued", version: 0 }), undefined);
  db.close();
  const reopened = openOrders(file);
  assert.deepEqual(reopened.list().at(-1), ready);
  assert.equal(reopened.change(order.id, { status: "queued", version: 1 }).status, "queued");
  reopened.close();
});
