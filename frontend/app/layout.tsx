import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "geoRAG — Defence Policy Intelligence",
  description: "Evidence-based defence policy and doctrine research.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
