import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function Button({
  className,
  variant = "secondary",
  type = "button",
  ...props
}: ComponentProps<"button"> & { variant?: "primary" | "secondary" | "quiet" }) {
  return <button type={type} className={cn("button", `button--${variant}`, className)} {...props} />;
}
