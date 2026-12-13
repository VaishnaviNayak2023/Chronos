import type { Metadata } from "next";
import "./globals.css";
import Shell from "@/components/Shell";

export const metadata: Metadata = {
  title: "CHRONOS — Smart City Digital Twin",
  description: "AI-powered urban intelligence: past reconstruction, live monitoring, future simulation and MCP-backed investigation over Tiger Cloud / TimescaleDB.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
