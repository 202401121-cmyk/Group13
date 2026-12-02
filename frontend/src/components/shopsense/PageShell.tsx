import { useState, type ReactNode } from "react";
import { Navbar } from "./Navbar";
import { Footer } from "./Footer";

export function PageShell({ children }: { children: ReactNode }) {
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    <div className="relative min-h-screen">
      <Navbar open={menuOpen} onOpenChange={setMenuOpen} />
      {/* While the small-screen menu is open, nothing behind it can take focus or be pressed. */}
      <main inert={menuOpen} className="relative">
        {children}
      </main>
      <div inert={menuOpen}>
        <Footer />
      </div>
    </div>
  );
}
