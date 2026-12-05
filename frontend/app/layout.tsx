import type { Metadata } from "next";
import { Shell } from "@/components/Shell";
import "./globals.css";

export const metadata: Metadata = {
  title: "FinMate AI",
  description: "Your money. Your goals. Your AI financial companion.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en-IN">
      <body className="font-sans">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
