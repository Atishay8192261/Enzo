import { describe, expect, it, mock } from "bun:test";
import { GatewayError } from "@enzo/sdk";
import { enter, fakeClient, screen, until } from "./testing.tsx";

describe("phone pings (ADR 0083)", () => {
  it("/phone on gives the topic to subscribe to; test, off and the status follow", async () => {
    const phoneOn = mock(async (server?: string) => ({
      on: true,
      server: server ?? "https://ntfy.sh",
      topic: "t0p1c",
      subscribe: `${server ?? "https://ntfy.sh"}/t0p1c`,
    }));
    const phoneTest = mock(async () => true);
    const phoneOff = mock(async () => ({
      on: false,
      server: "https://ntfy.sh",
      topic: null,
      subscribe: null,
    }));
    const client = fakeClient({ phoneOn, phoneTest, phoneOff });
    await using s = await screen(client, { width: 140, height: 50 });
    await enter(s, "/phone");
    await until(s, "Phone pings are off. /phone on");
    await enter(s, "/phone on");
    await until(s, "Or open https://ntfy.sh/t0p1c");
    expect(phoneOn).toHaveBeenCalledWith(undefined);
    await enter(s, "/phone on https://ntfy.example.com");
    await until(s, "Or open https://ntfy.example.com/t0p1c");
    expect(phoneOn).toHaveBeenLastCalledWith("https://ntfy.example.com");
    await enter(s, "/phone test");
    await until(s, "Test ping sent");
    await enter(s, "/phone off");
    await until(s, "the topic is forgotten");
    expect(phoneOff).toHaveBeenCalledTimes(1);
    await enter(s, "/phone off now");
    await until(s, "Usage: /phone, /phone on [your ntfy server], /phone off, or /phone test");
    expect(phoneOff).toHaveBeenCalledTimes(1);
    await enter(s, "/phone maybe");
    await until(s, /Usage: \/phone,[\s\S]*Usage: \/phone,/);
    expect(phoneOn).toHaveBeenCalledTimes(2);
  });

  it("says why the gateway refused a server, and when a test did not go out", async () => {
    const client = fakeClient({
      phoneOn: async () => {
        throw new GatewayError("HTTP 422: An ntfy server is an https:// address.", 422);
      },
      phoneTest: async () => false,
    });
    await using s = await screen(client, { width: 140 });
    await enter(s, "/phone on http://ntfy.example.com");
    await until(s, "An ntfy server is an https:// address.");
    await enter(s, "/phone test");
    await until(s, "The test ping did not go out");
  });
});
