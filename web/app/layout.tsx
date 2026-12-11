import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "StellaWiki",
  description: "内部代码架构知识服务",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}

