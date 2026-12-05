import { useState } from "react";
import { Eye, EyeOff } from "lucide-react";

/**
 * A password box with a show/hide button, so people can check what they typed.
 * Renders only the input and its button; the caller supplies the label, icon
 * and wrapper. Passes everything else straight to the <input>. The text is
 * hidden again whenever the box is re-mounted, never remembered.
 */
export function PasswordInput({ className = "", ...rest }) {
  const [shown, setShown] = useState(false);
  return (
    <>
      <input
        {...rest}
        type={shown ? "text" : "password"}
        className={`${className} pr-11`}
      />
      <button
        type="button"
        onClick={() => setShown((v) => !v)}
        aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown}
        title={shown ? "Hide password" : "Show password"}
        className="absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-white/5 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400/40"
      >
        {shown ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </>
  );
}
