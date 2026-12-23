import React, { useState } from "react";
import { Eye, EyeOff } from "lucide-react";

interface PasswordInputProps {
  label: string;
  value: string;
  onChange: (val: string) => void;
  placeholder?: string;
  showStrength?: boolean;
  error?: string;
}

function getStrength(pw: string): { label: string; color: string; pct: number } {
  if (!pw) return { label: "", color: "bg-slate-200", pct: 0 };
  let score = 0;
  if (pw.length >= 8) score++;
  if (/[A-Z]/.test(pw) && /[a-z]/.test(pw)) score++;
  if (/\d/.test(pw)) score++;
  if (/[^A-Za-z0-9]/.test(pw)) score++;
  if (score <= 1) return { label: "Weak", color: "bg-rose-500", pct: 25 };
  if (score === 2) return { label: "Fair", color: "bg-amber-500", pct: 55 };
  if (score === 3) return { label: "Good", color: "bg-blue-500", pct: 80 };
  return { label: "Strong", color: "bg-emerald-500", pct: 100 };
}

export const PasswordInput: React.FC<PasswordInputProps> = ({
  label,
  value,
  onChange,
  placeholder = "Enter password",
  showStrength = false,
  error,
}) => {
  const [visible, setVisible] = useState(false);
  const strength = showStrength ? getStrength(value) : null;

  return (
    <div className="space-y-1.5">
      <label className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
        {label}
      </label>
      <div className="relative">
        <input
          type={visible ? "text" : "password"}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          autoComplete="new-password"
          className={`w-full rounded-xl border bg-white py-2.5 pl-3.5 pr-10 text-xs outline-none transition dark:bg-slate-800 ${
            error
              ? "border-rose-500 focus:border-rose-600"
              : "border-slate-200 focus:border-blue-500 dark:border-slate-700"
          }`}
        />
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
          className="absolute right-2.5 top-2 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-700"
        >
          {visible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
        </button>
      </div>

      {strength && value && (
        <div className="space-y-1">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div className={`h-full transition-all ${strength.color}`} style={{ width: `${strength.pct}%` }} />
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Strength: <span className="font-semibold">{strength.label}</span>
          </p>
        </div>
      )}

      {error && <p className="text-[11px] font-medium text-rose-600 dark:text-rose-400">{error}</p>}
    </div>
  );
};
