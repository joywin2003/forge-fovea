"use client";

import { motion } from "framer-motion";
import { useRole } from "@/lib/role";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";

const roles: Role[] = ["customer", "admin"];

/** Segmented control. Mock RBAC made visible: switching this changes the
 *  `X-Role` header every request carries.
 *
 *  `shape` only follows the container: squared off in the left rail, round
 *  inside the floating pill. */
export default function RoleSwitcher({
  layoutId,
  shape = "rail",
}: {
  layoutId: string;
  shape?: "rail" | "pill";
}) {
  const { role, setRole } = useRole();
  const round = shape === "pill";

  return (
    <div
      className={cn(
        "flex border border-white/10 bg-muted/40 p-1",
        round ? "rounded-full" : "rounded-lg"
      )}
      role="group"
    >
      {roles.map((option) => {
        const isActive = role === option;
        return (
          <button
            key={option}
            type="button"
            onClick={() => setRole(option)}
            aria-pressed={isActive}
            className={cn(
              "relative flex-1 px-2 py-1.5 font-mono text-[10px] uppercase tracking-[0.12em] transition-colors duration-200",
              round ? "rounded-full" : "rounded-md",
              isActive ? "text-accent-foreground" : "text-faint hover:text-foreground"
            )}
          >
            {isActive && (
              <motion.span
                layoutId={layoutId}
                className={cn(
                  "absolute inset-0 -z-10 bg-accent",
                  round ? "rounded-full" : "rounded-md"
                )}
                transition={{ type: "spring", stiffness: 400, damping: 32 }}
              />
            )}
            {option}
          </button>
        );
      })}
    </div>
  );
}
