import type { Metadata } from "next";
import { Frame } from "@/components/navigation";
import { workspace } from "@/lib/api";
import "@fontsource-variable/inter/wght.css";
import "./globals.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: { default: "Регистр", template: "%s · Регистр" },
  description: "Клиенты и история взаимодействий компании",
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // Keep navigation and the retry action accessible during an API outage.
  const company = await workspace().catch(() => null);
  return (
    <html lang="ru">
      <body>
        <Frame company={company}>{children}</Frame>
      </body>
    </html>
  );
}
