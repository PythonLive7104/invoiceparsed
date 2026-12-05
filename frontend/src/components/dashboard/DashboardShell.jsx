import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { Smartphone } from "lucide-react";
import { promptInstall, useInstall } from "@/lib/install";
import {
  LayoutDashboard,
  History,
  Inbox as InboxIcon,
  Building2,
  ClipboardList,
  BarChart3,
  FileSpreadsheet,
  Sparkles,
  GitCompareArrows,
  ShieldAlert,
  Landmark,
  Receipt,
  Lock,
  ShieldCheck,
  Wallet,
  CreditCard,
  Webhook,
  Settings,
  LogOut,
  Menu,
  X,
} from "lucide-react";
import { Logo } from "@/components/ui/Logo";
import { UsageMeter } from "@/components/dashboard/UsageMeter";
import { cn, initials } from "@/lib/utils";
import { useAuth } from "@/lib/auth.jsx";

// `capability` names a plan capability from plans.py. An item whose
// capability the plan lacks is still SHOWN, with a lock, and still navigates —
// the page behind it makes the case for upgrading. Hiding it would mean
// customers never discover the module exists, which is the opposite of what a
// paywall is for. The server refuses the data either way.
// Grouped, because a flat list of sixteen is a list nobody scans. The top
// group is what people do every day; the rest are labelled by what they are
// for. A `null` label is a group with no heading.
const NAV_GROUPS = [
  {
    label: null,
    items: [
      { to: "/dashboard", label: "Extract", icon: LayoutDashboard, end: true },
      { to: "/dashboard/history", label: "History", icon: History },
      { to: "/dashboard/inbox", label: "Invoice inbox", icon: InboxIcon, capability: "payables" },
    ],
  },
  {
    label: "Insight",
    items: [
      { to: "/dashboard/ask", label: "Ask", icon: Sparkles, capability: "payables" },
      { to: "/dashboard/insights", label: "Insights", icon: BarChart3, capability: "payables" },
      { to: "/dashboard/anomalies", label: "Worth a look", icon: ShieldAlert, capability: "payables" },
    ],
  },
  {
    label: "Accounts payable",
    items: [
      { to: "/dashboard/suppliers", label: "Suppliers", icon: Building2, capability: "payables" },
      { to: "/dashboard/purchase-orders", label: "Purchase orders", icon: ClipboardList, capability: "payables" },
      { to: "/dashboard/matching", label: "Invoice matching", icon: GitCompareArrows, capability: "payables" },
      { to: "/dashboard/approvals", label: "Approvals", icon: ShieldCheck, capability: "payables" },
      { to: "/dashboard/payables", label: "Payables", icon: Wallet, capability: "payables" },
      { to: "/dashboard/reconciliation", label: "Reconciliation", icon: Landmark, capability: "payables" },
      { to: "/dashboard/tax", label: "Tax & withholding", icon: Receipt, capability: "payables" },
      { to: "/dashboard/accounting", label: "Export to accounting", icon: FileSpreadsheet, capability: "payables" },
    ],
  },
  {
    label: "Account",
    items: [
      { to: "/dashboard/api", label: "API & Webhooks", icon: Webhook },
      { to: "/dashboard/billing", label: "Billing", icon: CreditCard },
      { to: "/dashboard/settings", label: "Settings", icon: Settings },
    ],
  },
];

export default function DashboardShell() {
  const navigate = useNavigate();
  const { user, plan, usage, logout, has } = useAuth();
  const [open, setOpen] = useState(false);

  function onLogout() {
    logout();
    navigate("/login", { replace: true });
  }

  const sidebar = (
    <div className="flex h-full flex-col">
      <div className="px-5 py-5">
        <Logo to="/" />
      </div>

      {/* `min-h-0` + `overflow-y-auto`: without them a flex child will not
          shrink below its content, so on a shorter screen the bottom of the
          list - Billing, Settings - was simply cut off with no way to reach it. */}
      <nav
        aria-label="Main"
        className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 pb-2"
      >
        {NAV_GROUPS.map((group, index) => (
          <div key={group.label ?? `group-${index}`}>
            {group.label && (
              <div className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-600">
                {group.label}
              </div>
            )}
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={() => setOpen(false)}
                  className={({ isActive }) =>
                    cn(
                      "flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-all",
                      isActive
                        ? "bg-brand-500/15 text-white ring-1 ring-inset ring-brand-400/25"
                        : "text-slate-400 hover:bg-white/[0.04] hover:text-white",
                    )
                  }
                >
                  <item.icon size={17} />
                  <span className="flex-1">{item.label}</span>
                  {item.capability && !has(item.capability) && (
                    <Lock size={13} className="shrink-0 text-slate-600" />
                  )}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      <InstallLink />

      <div className="px-3 pb-3">
        <UsageMeter usage={usage} compact />
      </div>

      <div className="border-t border-white/[0.06] p-3">
        <div className="flex items-center gap-3 rounded-xl px-2 py-2">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand-gradient text-xs font-semibold text-white">
            {initials(user?.name || user?.email || "?")}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium text-white">
              {user?.name || user?.email?.split("@")[0]}
            </div>
            <div className="truncate text-xs capitalize text-slate-500">{plan} plan</div>
          </div>
          <button
            onClick={onLogout}
            title="Sign out"
            className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 transition-colors hover:bg-white/[0.06] hover:text-white"
          >
            <LogOut size={16} />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen overflow-x-clip lg:grid lg:grid-cols-[268px_1fr]">
      <aside className="sticky top-0 hidden h-screen border-r border-white/[0.06] bg-ink-900/40 backdrop-blur-xl lg:block">
        {sidebar}
      </aside>

      <div className="flex items-center justify-between border-b border-white/[0.06] bg-ink-950/80 px-4 py-3 backdrop-blur-xl lg:hidden">
        <Logo to="/" />
        <button
          onClick={() => setOpen(true)}
          className="grid h-10 w-10 place-items-center rounded-lg text-slate-200 hover:bg-white/[0.06]"
          aria-label="Open menu"
        >
          <Menu size={20} />
        </button>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setOpen(false)}
          />
          <div className="absolute left-0 top-0 h-full w-72 border-r border-white/10 bg-ink-900">
            <button
              onClick={() => setOpen(false)}
              className="absolute right-3 top-4 grid h-9 w-9 place-items-center rounded-lg text-slate-400 hover:bg-white/[0.06]"
              aria-label="Close menu"
            >
              <X size={18} />
            </button>
            {sidebar}
          </div>
        </div>
      )}

      <div className="min-w-0">
        <div className="mx-auto w-full max-w-6xl px-5 py-8 sm:px-8 lg:py-10">
          <Outlet />
        </div>
      </div>
    </div>
  );
}


// Always reachable, unlike the banner: one tap when the browser allows it,
// otherwise it opens Settings where the steps for this device are written out.
function InstallLink() {
  const status = useInstall();
  const navigate = useNavigate();
  if (status === "installed") return null;
  return (
    <div className="px-3 pb-2">
      <button
        type="button"
        onClick={() => (status === "ready" ? promptInstall() : navigate("/dashboard/settings"))}
        className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-slate-400 hover:bg-white/[0.04] hover:text-white"
      >
        <Smartphone size={17} />
        Install app
      </button>
    </div>
  );
}
