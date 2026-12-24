"use client";

import Link from "next/link";
import { createContext, Suspense, useContext, useMemo, useState, useEffect } from "react";
import type { ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { apiRequest, isDashboardSummary, normalizeApiBase } from "@/lib/api";
import { DEFAULT_COMPANION_URL, normalizeCompanionUrl } from "@/lib/companion";

type Auth = {
  base: string;
  token: string;
  setBase: (v: string) => void;
  setToken: (v: string) => void;
  logout: () => void;
  companionUrl: string;
  companionToken: string;
  setCompanionConnection: (url: string, companionToken: string) => void;
  disconnectCompanion: () => void;
};
const AuthContext = createContext<Auth | null>(null);
export function useAuth() { const value = useContext(AuthContext); if (!value) throw new Error("AuthProvider is missing"); return value; }

export function AuthProvider({ children }: { children: ReactNode }) {
  const [base, setBaseState] = useState(() => normalizeApiBase(process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000/api/v1"));
  const setBase = (value: string) => setBaseState(normalizeApiBase(value));
  const [token, setToken] = useState("");
  const [companionUrl, setCompanionUrl] = useState(DEFAULT_COMPANION_URL);
  const [companionToken, setCompanionToken] = useState("");
  const setCompanionConnection = (url: string, nextToken: string) => {
    setCompanionUrl(normalizeCompanionUrl(url));
    setCompanionToken(nextToken);
  };
  const disconnectCompanion = () => setCompanionToken("");
  const value = useMemo(
    () => ({
      base: base.replace(/\/$/, ""),
      token,
      setBase,
      setToken,
      logout: () => {
        setToken("");
        setCompanionToken("");
      },
      companionUrl,
      companionToken,
      setCompanionConnection,
      disconnectCompanion,
    }),
    [base, token, companionUrl, companionToken],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

const primaryLinks = [{ href: "/", label: "Overview", icon: "overview" }, { href: "/jobs", label: "Jobs", icon: "jobs" }, { href: "/candidates", label: "Candidates", icon: "candidates" }, { href: "/ai-recruiter", label: "AI Recruiter", icon: "assistant" }];
const paths: Record<string, string> = { overview: "M3 3h8v8H3z M13 3h8v5h-8z M13 10h8v11h-8z M3 13h8v8H3z", jobs: "M5 3h14v18H5z M8 7h8 M8 11h8 M8 15h5", candidates: "M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M20 8v6 M23 11h-6", assistant: "M12 3v3 M12 18v3 M3 12h3 M18 12h3 M5.6 5.6l2.1 2.1 M16.3 16.3l2.1 2.1 M18.4 5.6l-2.1 2.1 M7.7 16.3l-2.1 2.1 M9 9l6 6 M15 9l-6 6", settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.8 3.1-.2-.1a1.7 1.7 0 0 0-1.9.2 1.7 1.7 0 0 0-.8 1.5v.2H9v-.2a1.7 1.7 0 0 0-1.1-1.6 1.7 1.7 0 0 0-1.8.2l-.2.1-1.8-3.1.2-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-.9H3v-3.6h.2a1.7 1.7 0 0 0 1.6-1.1 1.7 1.7 0 0 0-.2-1.8l-.1-.2 3.1-1.8.1.2a1.7 1.7 0 0 0 1.9.3 1.7 1.7 0 0 0 .9-1.5V3h3.6v.2a1.7 1.7 0 0 0 1.1 1.6 1.7 1.7 0 0 0 1.8-.2l.2-.1 1.8 3.1-.2.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.5.9h.2v3.6h-.2a1.7 1.7 0 0 0-1.6 1.1z", search: "M20 20l-4.5-4.5 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0", moon: "M20.9 13A8.9 8.9 0 0 1 11 3.1 9 9 0 1 0 20.9 13z", sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v2 M12 20v2 M4.9 4.9l1.4 1.4 M17.7 17.7l1.4 1.4 M2 12h2 M20 12h2 M4.9 19.1l1.4-1.4 M17.7 6.3l1.4-1.4" };
function Icon({ name, size = 18 }: { name: string; size?: number }) { return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name] || paths.jobs} /></svg>; }
export function AppShell({ children }: { children: ReactNode }) {
  const { base, token, setToken, logout } = useAuth();
  const [authTab, setAuthTab] = useState<"account" | "token">("account");
  const [registerMode, setRegisterMode] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => { const theme = localStorage.getItem("resumeai-theme"); document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light"; }, []);
  async function handleAccountSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const endpoint = registerMode ? "/auth/register" : "/auth/login";
      const body = registerMode
        ? { email: email.trim(), password, display_name: displayName.trim() }
        : { email: email.trim(), password };
      const resp = await fetch(`${base}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        cache: "no-store",
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.message || "Authentication failed.");
      }
      setToken(String(data.access_token || ""));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }
  if (!token) return <main className="auth-screen"><section className="auth-story"><Link className="brand" href="/"><span className="brand-mark">R</span><span>resume<span className="brand-blue">ai</span><small>Recruiting intelligence</small></span></Link><div><p className="eyebrow">EVIDENCE FIRST · HUMAN LED</p><h1>Make every resume review more considered.</h1><p>Bring job requirements, resume evidence, and recruiter decisions into one clear workspace.</p></div><div className="auth-proof"><span>01</span><p><b>Transparent signals</b><small>See detected mentions and document similarity separately.</small></p></div><div className="auth-proof"><span>02</span><p><b>Human decisions</b><small>Shortlisting and hiring decisions stay with your team.</small></p></div><small className="auth-footer">ResumeAI · Recruiter workspace</small></section><section className="auth-panel"><div className="auth-card"><p className="eyebrow">SECURE API CONNECTION</p><h2>Welcome to ResumeAI</h2><p className="muted">Sign in with your recruiter account or connect using a local API token.</p><div className="settings-actions" style={{ marginBottom: 14 }}><button type="button" className={authTab === "account" ? "primary" : "secondary"} onClick={() => { setAuthTab("account"); setError(""); }}>Account sign in</button><button type="button" className={authTab === "token" ? "primary" : "secondary"} onClick={() => { setAuthTab("token"); setError(""); }}>API token</button></div>{authTab === "account" ? <form onSubmit={handleAccountSubmit}>{registerMode && <><label htmlFor="display-name">Full name</label><input id="display-name" value={displayName} onChange={e => setDisplayName(e.target.value)} placeholder="Recruiter Name" required /></>}<label htmlFor="auth-email">Email</label><input id="auth-email" type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="recruiter@company.com" required /><label htmlFor="auth-password">Password</label><input id="auth-password" type="password" autoComplete={registerMode ? "new-password" : "current-password"} value={password} onChange={e => setPassword(e.target.value)} placeholder={registerMode ? "At least 10 characters" : "Password"} required minLength={registerMode ? 10 : 1} /><button className="primary full" type="submit" disabled={busy}>{busy ? "Signing in…" : registerMode ? "Create recruiter account" : "Sign in"}<span>→</span></button><button type="button" className="text-button" style={{ marginTop: 10 }} onClick={() => { setRegisterMode(v => !v); setError(""); }}>{registerMode ? "Already have an account? Sign in" : "Need an account? Register"}</button></form> : <form onSubmit={async e => { e.preventDefault(); setBusy(true); setError(""); try { await apiRequest(base, draft.trim(), "/dashboard/summary", {}, isDashboardSummary); setToken(draft.trim()); } catch (err) { setError(err instanceof Error ? err.message : "Could not connect to ResumeAI."); } finally { setBusy(false); } }}><label htmlFor="token">Recruiter API token</label><input id="token" type="password" autoComplete="off" value={draft} onChange={e => setDraft(e.target.value)} placeholder="Paste your API token" required /><button className="primary full" type="submit" disabled={busy}>{busy ? "Verifying connection…" : "Connect to workspace"}<span>→</span></button></form>}{error && <div role="alert" className="alert error">{error}</div>}<p className="tiny">Session credentials are kept in tab memory only and cleared on refresh or sign out.</p></div></section></main>;
  return <div className={`app-layout${collapsed ? " sidebar-collapsed" : ""}`}><aside className="sidebar"><Link className="brand" href="/" aria-label="ResumeAI overview"><span className="brand-mark">R</span><span className="brand-word">resume<span className="brand-blue">ai</span><small>Talent workspace</small></span></Link><div className="nav-label">WORKSPACE</div><WorkspaceNavigation collapsed={collapsed}/><div className="sidebar-bottom"><Link href="/settings" className="nav-link settings-link"><Icon name="settings"/><span>Settings</span></Link><div className="profile-chip"><div className="avatar" aria-hidden="true">R</div><div className="profile-info"><b>Recruiter</b><small>Connected</small></div><button aria-label="Sign out" title="Sign out" onClick={logout} className="icon-button">↗</button></div><button className="collapse-sidebar" onClick={() => setCollapsed(value => !value)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>{collapsed ? "→" : "←"}<span>{collapsed ? "Expand" : "Collapse"}</span></button></div></aside><main className="main-area"><Suspense fallback={<div className="topbar"/>}><WorkspaceHeader onSignOut={logout} onToggleTheme={() => { const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = next; localStorage.setItem("resumeai-theme", next); }}/></Suspense><div className="page-content">{children}</div></main><Suspense fallback={null}><MobileNavigation/></Suspense></div>;
}
function WorkspaceNavigation({ collapsed = false }: { collapsed?: boolean }) {
  const pathname=usePathname();
  return <nav aria-label="Main navigation">{primaryLinks.map(link=><Link key={link.href} href={link.href} title={collapsed ? link.label : undefined} className={`nav-link${pathname===link.href||(link.href!=="/"&&pathname.startsWith(link.href))?" active":""}`} aria-current={pathname===link.href||(link.href!=="/"&&pathname.startsWith(link.href))?"page":undefined}><span className="nav-icon"><Icon name={link.icon}/></span><span className="nav-text">{link.label}</span></Link>)}</nav>;
}
function MobileNavigation() { const pathname=usePathname(); return <nav className="mobile-navigation" aria-label="Mobile navigation">{[...primaryLinks,{href:"/settings",label:"Settings",icon:"settings"}].map(link=><Link key={link.href} href={link.href} aria-current={pathname===link.href||(link.href!=="/"&&pathname.startsWith(link.href))?"page":undefined}><Icon name={link.icon} size={19}/><span>{link.label}</span></Link>)}</nav>; }
function WorkspaceHeader({ onSignOut, onToggleTheme }: { onSignOut: () => void; onToggleTheme: () => void }) { const pathname=usePathname(); const router=useRouter(); const [search,setSearch]=useState(""); const [accountOpen,setAccountOpen]=useState(false); const segment=pathname.split("/").filter(Boolean); const label:Record<string,string>={"ai-recruiter":"AI Recruiter","ai-models":"AI Models",jobs:"Jobs",candidates:"Candidates",settings:"Settings",matching:"Matching",batches:"Resume batches",comparison:"Comparison",evaluation:"Evaluation",cdm:"Resume data model",models:"AI models","model-management":"AI models",system:"System"}; const crumbs=segment.map((item,index)=>({label:label[item]||(/^[0-9a-f-]{16,}$/i.test(item)?`Job ${item.slice(0,8)}`:item.replaceAll("-"," ")),href:`/${segment.slice(0,index+1).join("/")}`})); return <header className="topbar"><div className="header-context"><span className="online-dot"/><nav aria-label="Breadcrumb"><Link href="/">Workspace</Link>{crumbs.map((item,index)=><span key={item.href}><i>›</i>{index===crumbs.length-1?<b>{item.label}</b>:<Link href={item.href}>{item.label}</Link>}</span>)}</nav></div><form className="global-search" role="search" onSubmit={event=>{event.preventDefault();if(search.trim())router.push(`/candidates?search=${encodeURIComponent(search.trim())}`)}}><Icon name="search" size={17}/><input aria-label="Search candidates" placeholder="Search candidates…" value={search} onChange={event=>setSearch(event.target.value)}/></form><div className="top-actions"><button className="icon-button theme-toggle" onClick={onToggleTheme} aria-label="Toggle color theme" title="Toggle color theme"><Icon name="moon"/></button><div className="account-menu-wrap"><button className="account-trigger" aria-expanded={accountOpen} onClick={()=>setAccountOpen(value=>!value)}><span className="avatar small-avatar">R</span><span>Recruiter</span><span aria-hidden="true">⌄</span></button>{accountOpen&&<div className="account-menu"><span><b>Recruiter</b><small>Authenticated session</small></span><Link href="/settings" onClick={()=>setAccountOpen(false)}>Settings</Link><button onClick={onSignOut}>Sign out</button></div>}</div></div></header>; }
export function PageHeader({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description?: string; action?: ReactNode }) { return <div className="page-header"><div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p className="muted">{description}</p>}</div>{action && <div className="header-action">{action}</div>}</div>; }
export function Badge({ children, tone = "gray" }: { children: ReactNode; tone?: string }) { return <span className={`badge ${tone}`}>{children}</span>; }






