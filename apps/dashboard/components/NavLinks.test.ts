import { describe, expect, it } from "vitest";
import { isActive } from "@/components/NavLinks";
const ID = "00000000-0000-0000-0000-000000000001";
describe("isActive", () => {
  it.each([
    ["/", "/", true],
    ["/", "/incidents", false],
    ["/incidents", "/incidents", true],
    ["/incidents", `/incidents/${ID}`, true],
    ["/incidents", `/traces/${ID}`, false],
    ["/demo", `/traces/${ID}`, false],
    ["/", `/traces/${ID}`, false],
    ["/demo", "/demo", true],
    ["/incidents", "/demo", false],
    ["/demo", "/demo-other", false],
  ])("isActive(%s, %s) is %s", (href, path, expected) => {
    expect(isActive(href, path)).toBe(expected);
  });
});
