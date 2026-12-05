import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";

// The "IP" tile: the same mark as the favicon and the installed-app icon, so
// the site, the browser tab and the home-screen icon are one logo.
export function LogoMark({ className }) {
  return (
    <svg viewBox="0 0 512 512" className={cn("shrink-0", className)} role="img" aria-label="InvoiceParsed">
      <rect x="4" y="4" width="504" height="504" rx="104" fill="#0d1421" stroke="#818cf8" strokeWidth="8" />
      <rect x="155" y="175" width="44" height="160" fill="#fff" />
      <path
        fill="#818cf8"
        fillRule="evenodd"
        d="M235 175h58c47 0 75 27 75 62s-28 62-75 62h-15v36h-43zM278 213v47h14c20 0 31-9 31-23s-11-24-31-24z"
      />
    </svg>
  );
}

export function Logo({ className, to = "/" }) {
  return (
    <Link to={to} className={cn("group inline-flex items-center gap-2.5", className)}>
      <LogoMark className="h-9 w-9 transition-transform group-hover:scale-105" />
      <span className="text-lg font-semibold tracking-tight text-white">
        Invoice<span className="gradient-text">Parsed</span>
      </span>
    </Link>
  );
}
