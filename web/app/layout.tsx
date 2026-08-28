import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {title:"履历星球 · AI简历工作台",description:"从真实经历到岗位定制简历"};
export default function Layout({children}:{children:React.ReactNode}){return <html lang="zh-CN"><body>{children}</body></html>}
