import assert from "node:assert/strict";
import { once } from "node:events";
import test from "node:test";
import { serve } from "../server.js";

test("create, complete and reject a conflicting update over HTTP", async (t) => {
  const server = serve(":memory:");
  t.after(() => server.close());
  await once(server, "listening");
  const url = `http://127.0.0.1:${server.address().port}/api/orders`;
  const headers = { "Content-Type": "application/json" };
  const post = (data) => fetch(url, { method: "POST", headers, body: JSON.stringify(data) });
  assert.equal((await post({})).status, 400);
  const response = await post({ name: "Cleo", drink: "Matcha", style: "Hot" });
  assert.equal(response.status, 201);
  const { id, version } = await response.json();
  const patch = () => fetch(`${url}/${id}`, {
    method: "PATCH", headers, body: JSON.stringify({ status: "ready", version }),
  });
  assert.equal((await patch()).status, 200);
  assert.equal((await patch()).status, 409);
  const { orders } = await (await fetch(url)).json();
  assert.equal(orders.at(-1).status, "ready");
});
