import type { ButtonHTMLAttributes } from "react";

// USWDS default button.
export function Button({ className = "", ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`rounded bg-primary px-5 py-3 font-bold text-white hover:bg-primary-dark active:bg-primary-darker disabled:bg-base-lighter disabled:text-base-dark ${className}`}
    />
  );
}
