import { cva } from "class-variance-authority";

/**
 * Classes for ShopSense's buttons, also used on links that look like buttons. The name is kept from the rounded
 * design; since S6-26 they have the reference's 8 px corners: a near-black solid button for the main action, a white
 * one with a hairline edge beside it.
 */
export const pillButton = cva(
  "shopsense-button inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-all duration-200 disabled:opacity-50 disabled:pointer-events-none",
  {
    variants: {
      variant: {
        // The transparent border is invisible normally and becomes the button's edge in forced-colours mode.
        primary:
          "primary-button border border-transparent bg-cta text-cta-foreground shadow-soft active:brightness-95",
        ghost: "text-foreground hover:bg-secondary",
        outline:
          "border border-border bg-card text-foreground shadow-soft hover:border-foreground/25 hover:bg-secondary/60",
        link: "text-primary underline-offset-4 hover:underline [&>svg]:transition-transform hover:[&>svg]:translate-x-0.5 motion-reduce:hover:[&>svg]:translate-x-0",
      },
      // Every size is at least 44 px tall: the smallest touch target ShopSense allows.
      size: {
        sm: "h-11 px-3.5 text-[13.5px]",
        md: "h-11 px-4 text-sm",
        lg: "h-12 px-5 text-[15px]",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);
