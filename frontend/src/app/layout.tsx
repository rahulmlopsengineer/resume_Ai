import type { Metadata } from "next";
import "./globals.css";
import "./recruiter.css";
import { AppShell, AuthProvider } from "./components";
export const metadata: Metadata = { title: "ResumeAI | Recruiter workspace", description: "Resume intelligence and candidate review workspace." };
export default function RootLayout({ children }: LayoutProps<"/">) { return <html lang="en" className="h-full antialiased"><body className="min-h-full"><AuthProvider><AppShell>{children}</AppShell></AuthProvider></body></html>; }
