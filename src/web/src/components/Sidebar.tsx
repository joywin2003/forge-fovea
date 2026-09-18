"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { ChartBarIcon, ChatCircleIcon, DatabaseIcon } from "@phosphor-icons/react";
import { useRole } from "@/lib/role";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";
import RoleSwitcher from "./RoleSwitcher";

type NavItem = {
  label: string;
  href: string;
  Icon: typeof ChatCircleIcon;
  roles: Role[];
};

const navItems: NavItem[] = [
  { label: "Search", href: "/search", Icon: ChatCircleIcon, roles: ["customer", "admin"] },
  { label: "Admin", href: "/admin", Icon: DatabaseIcon, roles: ["admin"] },
  { label: "Benchmarks", href: "/benchmarks", Icon: ChartBarIcon, roles: ["admin"] },
];

/** One component, two renderings: a fixed left rail above md, the portfolio's
 *  floating bottom pill below it. The active-item logic is shared, so the two
 *  cannot disagree. Each rendering owns its own layoutId because both stay
 *  mounted and framer-motion tracks a layoutId globally. */
export default function Sidebar() {
  const pathname = usePathname();
  const { role } = useRole();
  const items = navItems.filter((item) => item.roles.includes(role));

  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);

  return (
    <>
      <nav
        aria-label="Sections"
        className="fixed inset-y-0 left-0 z-40 hidden w-56 flex-col border-r border-line bg-card/40 px-4 py-6 backdrop-blur md:flex"
      >
        <Link href="/search" className="px-2 font-display text-base font-medium tracking-tight">
          Fovea
        </Link>
        <p className="meta mt-1 px-2">product search</p>

        <ul className="mt-8 flex flex-col gap-1">
          {items.map(({ label, href, Icon }) => {
            const active = isActive(href);
            return (
              <li key={href} className="relative">
                <Link
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "relative z-10 flex items-center gap-2.5 rounded-lg px-3 py-2 transition-colors duration-200",
                    active
                      ? "text-accent-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {active && (
                    <motion.span
                      layoutId="nav-pill-rail"
                      className="absolute inset-0 -z-10 rounded-lg bg-accent"
                      transition={{ type: "spring", stiffness: 400, damping: 32 }}
                    />
                  )}
                  <Icon size={16} weight={active ? "fill" : "regular"} />
                  <span className="font-mono text-[11px] uppercase tracking-[0.12em]">{label}</span>
                </Link>
              </li>
            );
          })}
        </ul>

        <div className="mt-auto">
          <p className="meta mb-2 px-1">role</p>
          <RoleSwitcher layoutId="role-pill-rail" />
        </div>
      </nav>

      <motion.nav
        aria-label="Sections"
        className="fixed inset-x-0 bottom-5 z-50 mx-auto w-full max-w-sm px-4 md:hidden"
        initial={{ opacity: 0, y: 40 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className="rounded-full border border-white/10 bg-card/70 p-1.5 shadow-2xl shadow-black/40 backdrop-blur-lg">
          <ul className="flex w-full items-center gap-1">
            {items.map(({ label, href, Icon }) => {
              const active = isActive(href);
              return (
                <li key={href} className="relative">
                  <Link
                    href={href}
                    aria-label={label}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "relative z-10 flex items-center justify-center rounded-full px-3 py-2 transition-colors duration-200",
                      active
                        ? "text-accent-foreground"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {active && (
                      <motion.span
                        layoutId="nav-pill-mobile"
                        className="absolute inset-0 -z-10 rounded-full bg-accent"
                        transition={{ type: "spring", stiffness: 400, damping: 32 }}
                      />
                    )}
                    <Icon size={20} weight={active ? "fill" : "regular"} />
                  </Link>
                </li>
              );
            })}
            <li className="ml-auto w-[9rem]">
              <RoleSwitcher layoutId="role-pill-mobile" shape="pill" />
            </li>
          </ul>
        </div>
      </motion.nav>
    </>
  );
}
