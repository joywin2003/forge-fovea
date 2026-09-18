import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import "./globals.css";
import AppShell from "@/components/AppShell";
import { RoleProvider } from "@/lib/role";

/* Self-hosted latin subsets, carried over from the portfolio. Keeps builds
   working without reaching Google Fonts, and drops the runtime request. */
const sans = localFont({
  src: "../../public/fonts/Inter-Variable.woff2",
  weight: "100 900",
  variable: "--font-sans",
  display: "swap",
});

const display = localFont({
  src: "../../public/fonts/SpaceGrotesk-Variable.woff2",
  weight: "300 700",
  variable: "--font-display",
  display: "swap",
});

const mono = localFont({
  src: "../../public/fonts/JetBrainsMono-Variable.woff2",
  weight: "100 800",
  variable: "--font-mono",
  display: "swap",
});

export const viewport: Viewport = {
  themeColor: "#121212",
};

export const metadata: Metadata = {
  title: "Fovea | Product search",
  description: "Search for e-commerce sellers, demoed on Amazon's ESCI dataset.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html
      lang="en"
      className={`dark ${sans.variable} ${display.variable} ${mono.variable}`}
      style={{ colorScheme: "dark" }}
    >
      <body className="font-sans antialiased">
        <a
          href="#content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-lg focus:border focus:border-white/15 focus:bg-card focus:px-4 focus:py-2 focus:font-mono focus:text-[11px] focus:uppercase focus:tracking-[0.1em] focus:text-foreground"
        >
          Skip to content
        </a>
        <RoleProvider>
          <AppShell>{children}</AppShell>
        </RoleProvider>
      </body>
    </html>
  );
}
