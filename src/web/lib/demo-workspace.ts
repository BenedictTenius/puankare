import "server-only";
import { cookies } from "next/headers";
import { createHmac } from "node:crypto";

export async function financeDemo() {
  return (await cookies()).get("registr_demo_space")?.value === "finance";
}
export async function workspaceCredential() {
  const token = process.env.REGISTR_DEMO_TOKEN ?? "";
  return (await financeDemo())
    ? createHmac("sha256", token)
        .update("registr-demo-finance-v1")
        .digest("hex")
    : token;
}
