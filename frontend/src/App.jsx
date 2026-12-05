import { lazy, Suspense, useEffect } from "react";
import { Routes, Route, Navigate, useLocation } from "react-router-dom";
import { useAuth } from "@/lib/auth.jsx";
import { trackPageview } from "@/lib/analytics";
import { InstallPrompt } from "@/components/InstallPrompt";
import { ChatWidget } from "@/components/support/ChatWidget";
import Landing from "@/pages/Landing.jsx";
import { Loader2 } from "lucide-react";

// Landing is the LCP page → loaded eagerly. Everything else is code-split so it
// stays out of the homepage's initial JS bundle (Core Web Vitals).
const Login = lazy(() => import("@/pages/Login.jsx"));
const Signup = lazy(() => import("@/pages/Signup.jsx"));
const ForgotPassword = lazy(() => import("@/pages/ForgotPassword.jsx"));
const ResetPassword = lazy(() => import("@/pages/ResetPassword.jsx"));
const GoogleCallback = lazy(() => import("@/pages/GoogleCallback.jsx"));
const VerifyEmail = lazy(() => import("@/pages/VerifyEmail.jsx"));
const Faq = lazy(() => import("@/pages/Faq.jsx"));
const Pricing = lazy(() => import("@/pages/Pricing.jsx"));
const About = lazy(() => import("@/pages/About.jsx"));
const AccountsPayable = lazy(() => import("@/pages/AccountsPayable.jsx"));
const Contact = lazy(() => import("@/pages/Contact.jsx"));
const ApiDocs = lazy(() => import("@/pages/ApiDocs.jsx"));
const BlogIndex = lazy(() => import("@/pages/BlogIndex.jsx"));
const BlogPost = lazy(() => import("@/pages/BlogPost.jsx"));
const CompareIndex = lazy(() => import("@/pages/CompareIndex.jsx"));
const ComparePage = lazy(() => import("@/pages/ComparePage.jsx"));
const UseCaseIndex = lazy(() => import("@/pages/UseCaseIndex.jsx"));
const UseCasePage = lazy(() => import("@/pages/UseCasePage.jsx"));
const DashboardShell = lazy(() => import("@/components/dashboard/DashboardShell.jsx"));
const DashboardHome = lazy(() => import("@/pages/DashboardHome.jsx"));
const History = lazy(() => import("@/pages/History.jsx"));
const ExtractionDetail = lazy(() => import("@/pages/ExtractionDetail.jsx"));
const Suppliers = lazy(() => import("@/pages/Suppliers.jsx"));
const PurchaseOrders = lazy(() => import("@/pages/PurchaseOrders.jsx"));
const PurchaseOrderDetail = lazy(() => import("@/pages/PurchaseOrderDetail.jsx"));
const InvoiceMatching = lazy(() => import("@/pages/InvoiceMatching.jsx"));
const Approvals = lazy(() => import("@/pages/Approvals.jsx"));
const Payables = lazy(() => import("@/pages/Payables.jsx"));
const Reconciliation = lazy(() => import("@/pages/Reconciliation.jsx"));
const Tax = lazy(() => import("@/pages/Tax.jsx"));
const Insights = lazy(() => import("@/pages/Insights.jsx"));
const Anomalies = lazy(() => import("@/pages/Anomalies.jsx"));
const Inbox = lazy(() => import("@/pages/Inbox.jsx"));
const Assistant = lazy(() => import("@/pages/Assistant.jsx"));
const AccountingExport = lazy(() => import("@/pages/AccountingExport.jsx"));
const SupplierDetail = lazy(() => import("@/pages/SupplierDetail.jsx"));
const Billing = lazy(() => import("@/pages/Billing.jsx"));
const CheckoutReturn = lazy(() => import("@/pages/CheckoutReturn.jsx"));
const ApiSettings = lazy(() => import("@/pages/ApiSettings.jsx"));
const Settings = lazy(() => import("@/pages/Settings.jsx"));

/** Count one pageview per client-side route change (the analytics scripts are
 *  loaded in "manual" mode precisely so this is the only source of pageviews). */
function usePageviews() {
  const { pathname } = useLocation();
  useEffect(() => {
    trackPageview(pathname);
  }, [pathname]);
}

function FullScreenLoader() {
  return (
    <div className="grid min-h-screen place-items-center">
      <Loader2 className="animate-spin text-brand-400" size={28} />
    </div>
  );
}

function Protected({ children }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <FullScreenLoader />;
  if (!user)
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  return children;
}

function PublicOnly({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <FullScreenLoader />;
  if (user) return <Navigate to="/dashboard" replace />;
  return children;
}

export default function App() {
  usePageviews();

  return (
    <>
    <Suspense fallback={<FullScreenLoader />}>
        <Routes>
          <Route path="/" element={<Landing />} />

          {/* Marketing / SEO content */}
          <Route path="/pricing" element={<Pricing />} />
          <Route path="/about" element={<About />} />
          <Route path="/accounts-payable" element={<AccountsPayable />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="/docs" element={<ApiDocs />} />
          <Route path="/faq" element={<Faq />} />
          <Route path="/blog" element={<BlogIndex />} />
          <Route path="/blog/:slug" element={<BlogPost />} />
          <Route path="/compare" element={<CompareIndex />} />
          <Route path="/compare/:slug" element={<ComparePage />} />
          <Route path="/use-cases" element={<UseCaseIndex />} />
          <Route path="/use-cases/:slug" element={<UseCasePage />} />

          <Route
            path="/login"
            element={
              <PublicOnly>
                <Login />
              </PublicOnly>
            }
          />
          <Route
            path="/signup"
            element={
              <PublicOnly>
                <Signup />
              </PublicOnly>
            }
          />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/auth/google" element={<GoogleCallback />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          <Route
            path="/dashboard"
            element={
              <Protected>
                <DashboardShell />
              </Protected>
            }
          >
            <Route index element={<DashboardHome />} />
            <Route path="history" element={<History />} />
            <Route path="extractions/:id" element={<ExtractionDetail />} />
            <Route path="suppliers" element={<Suppliers />} />
            <Route path="suppliers/:id" element={<SupplierDetail />} />
            <Route path="purchase-orders" element={<PurchaseOrders />} />
            <Route path="purchase-orders/:id" element={<PurchaseOrderDetail />} />
            <Route path="matching" element={<InvoiceMatching />} />
            <Route path="approvals" element={<Approvals />} />
            <Route path="payables" element={<Payables />} />
            <Route path="reconciliation" element={<Reconciliation />} />
            <Route path="tax" element={<Tax />} />
            <Route path="insights" element={<Insights />} />
            <Route path="anomalies" element={<Anomalies />} />
            <Route path="inbox" element={<Inbox />} />
            <Route path="ask" element={<Assistant />} />
            <Route path="accounting" element={<AccountingExport />} />
            <Route path="api" element={<ApiSettings />} />
            <Route path="billing" element={<Billing />} />
            <Route path="billing/return" element={<CheckoutReturn />} />
            <Route path="settings" element={<Settings />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
    </Suspense>
    <InstallPrompt />
    <ChatWidget />
    </>
  );
}
