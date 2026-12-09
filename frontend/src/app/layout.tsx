import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AuditChess",
  description: "Personal chess analysis and intelligence platform",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="de">
      <body>{children}</body>
    </html>
  );
}
