import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "Rewind — Recovery control plane",
  description:
    "Inspect local agent checkpoints, recovery readiness, external effects, and recorded usage.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>{children}</body>
    </html>
  );
}
