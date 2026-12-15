import { createElement, type ReactElement } from "react";

export type CategoryIconKey =
  | "groceries"
  | "fuel"
  | "dining"
  | "transport"
  | "housing"
  | "utilities"
  | "health"
  | "shopping"
  | "entertainment"
  | "software"
  | "hosting"
  | "design"
  | "travel"
  | "education"
  | "supplies"
  | "services"
  | "hardware"
  | "operations"
  | "income"
  | "coffee"
  | "fitness"
  | "gifts"
  | "taxes"
  | "marketing"
  | "subscriptions"
  | "pets"
  | "insurance"
  | "default";

export const CATEGORY_ICON_OPTIONS: readonly {
  icon: CategoryIconKey;
  label: string;
}[] = [
  { icon: "groceries", label: "Groceries" },
  { icon: "dining", label: "Dining" },
  { icon: "coffee", label: "Coffee" },
  { icon: "housing", label: "Housing" },
  { icon: "utilities", label: "Utilities" },
  { icon: "fuel", label: "Fuel" },
  { icon: "transport", label: "Transport" },
  { icon: "health", label: "Health" },
  { icon: "fitness", label: "Fitness" },
  { icon: "shopping", label: "Shopping" },
  { icon: "gifts", label: "Gifts" },
  { icon: "pets", label: "Pets" },
  { icon: "software", label: "Software" },
  { icon: "subscriptions", label: "Subscriptions" },
  { icon: "hosting", label: "Cloud" },
  { icon: "hardware", label: "Hardware" },
  { icon: "design", label: "Design" },
  { icon: "travel", label: "Travel" },
  { icon: "entertainment", label: "Leisure" },
  { icon: "services", label: "Services" },
  { icon: "supplies", label: "Supplies" },
  { icon: "operations", label: "Operations" },
  { icon: "education", label: "Education" },
  { icon: "taxes", label: "Taxes & Fees" },
  { icon: "marketing", label: "Marketing" },
  { icon: "insurance", label: "Insurance" },
  { icon: "income", label: "Income" },
  { icon: "default", label: "General" },
];

type SvgProps = {
  width: number;
  height: number;
  viewBox: string;
  fill: "none";
  className?: string;
  "aria-hidden": true;
};

type GlyphRenderer = (svgProps: SvgProps) => ReactElement;

const CATEGORY_ICON_GLYPHS: Record<CategoryIconKey, GlyphRenderer> = {
  groceries: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M3.2 4.5h2.1l1.5 7.4a1.2 1.2 0 0 0 1.2 1h6.8a1.2 1.2 0 0 0 1.15-.88l1.15-4.32H6.1",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
      createElement("circle", { cx: "8.2", cy: "15.8", r: "1.1", fill: "currentColor" }),
      createElement("circle", { cx: "14.4", cy: "15.8", r: "1.1", fill: "currentColor" }),
    ),

  fuel: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4.5 16V5.5A1.5 1.5 0 0 1 6 4h5a1.5 1.5 0 0 1 1.5 1.5V16M3.5 16h10",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
      createElement("rect", {
        x: "6.5",
        y: "6.2",
        width: "4",
        height: "3",
        rx: "0.6",
        stroke: "currentColor",
        strokeWidth: "1.4",
      }),
      createElement("path", {
        d: "M12.5 8.5h1.3a1.2 1.2 0 0 1 1.2 1.2v3.6a1.2 1.2 0 0 0 2.4 0V7.6l-1.7-1.7",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
    ),

  dining: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4.5 8h8.5v4.2a3.3 3.3 0 0 1-3.3 3.3H7.8a3.3 3.3 0 0 1-3.3-3.3V8Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M13 9h1.3a1.9 1.9 0 0 1 0 3.8H13M6.8 5.4c0-.8.7-1.1.7-1.9M10.2 5.4c0-.8.7-1.1.7-1.9",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
      }),
    ),

  coffee: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4.2 8.2h8.8v3.6a3.4 3.4 0 0 1-3.4 3.4H7.6a3.4 3.4 0 0 1-3.4-3.4V8.2Z",
        fill: "currentColor",
        fillOpacity: "0.14",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M13 9.2h1.4a1.75 1.75 0 0 1 0 3.5H13M3.5 16.5h10.2M6.8 5.6c0-.8.6-1.1.6-1.8M10.2 5.6c0-.8.6-1.1.6-1.8",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
      }),
    ),

  transport: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4 11.5 5.3 7.2A1.5 1.5 0 0 1 6.7 6h6.6a1.5 1.5 0 0 1 1.4 1.2L16 11.5",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("rect", {
        x: "3.2",
        y: "11",
        width: "13.6",
        height: "3.8",
        rx: "1.2",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("path", {
        d: "M5.5 14.8V16M14.5 14.8V16M6.2 12.9h.8M13 12.9h.8",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
      }),
    ),

  housing: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M3.5 9.6 10 4.2l6.5 5.4",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M5.2 8.4V15.5a1 1 0 0 0 1 1h7.6a1 1 0 0 0 1-1V8.4",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M8.6 16.5v-4h2.8v4",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinejoin: "round",
      }),
    ),

  utilities: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M11.2 3.5 5.5 11h4.3l-1 5.5 5.7-7.5h-4.3l1-5.5Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
    ),

  health: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M10 16.2s-5.8-3.5-5.8-7.6A3.4 3.4 0 0 1 10 6.2a3.4 3.4 0 0 1 5.8 2.4c0 4.1-5.8 7.6-5.8 7.6Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M6.5 10.2h2l1-1.9 1.3 3.4.9-1.5h1.8",
        stroke: "currentColor",
        strokeWidth: "1.45",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
    ),

  fitness: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("rect", {
        x: "4.6",
        y: "6.4",
        width: "2.3",
        height: "7.2",
        rx: "1",
        fill: "currentColor",
        fillOpacity: "0.16",
        stroke: "currentColor",
        strokeWidth: "1.55",
      }),
      createElement("rect", {
        x: "13.1",
        y: "6.4",
        width: "2.3",
        height: "7.2",
        rx: "1",
        fill: "currentColor",
        fillOpacity: "0.16",
        stroke: "currentColor",
        strokeWidth: "1.55",
      }),
      createElement("path", {
        d: "M6.9 10h6.2M2.8 8v4M17.2 8v4",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
      }),
    ),

  shopping: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M5 7.5h10l-.8 8a1.4 1.4 0 0 1-1.4 1.2H7.2a1.4 1.4 0 0 1-1.4-1.2L5 7.5Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M7.5 7.5V6a2.5 2.5 0 0 1 5 0v1.5",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
      }),
    ),

  gifts: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("rect", {
        x: "3.5",
        y: "7.5",
        width: "13",
        height: "2.8",
        rx: "1",
        fill: "currentColor",
        fillOpacity: "0.16",
        stroke: "currentColor",
        strokeWidth: "1.55",
      }),
      createElement("path", {
        d: "M4.8 10.3v5.1a1.2 1.2 0 0 0 1.2 1.2h8a1.2 1.2 0 0 0 1.2-1.2v-5.1M10 7.5v9.1",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M10 7.5H7.6a1.55 1.55 0 1 1 1.55-1.55L10 7.5Zm0 0h2.4a1.55 1.55 0 1 0-1.55-1.55L10 7.5Z",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinejoin: "round",
      }),
    ),

  pets: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M10 10.6c2.1 0 3.7 1.6 3.7 3.2 0 1.2-.9 2-2.1 2-.6 0-1.1-.25-1.6-.25s-1 .25-1.6.25c-1.2 0-2.1-.8-2.1-2 0-1.6 1.6-3.2 3.7-3.2Z",
        fill: "currentColor",
        fillOpacity: "0.18",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinejoin: "round",
      }),
      createElement("circle", { cx: "5.2", cy: "8.8", r: "1.25", fill: "currentColor" }),
      createElement("circle", { cx: "8.1", cy: "6.4", r: "1.25", fill: "currentColor" }),
      createElement("circle", { cx: "11.9", cy: "6.4", r: "1.25", fill: "currentColor" }),
      createElement("circle", { cx: "14.8", cy: "8.8", r: "1.25", fill: "currentColor" }),
    ),

  entertainment: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M3.5 6.5a1.2 1.2 0 0 1 1.2-1.2h10.6a1.2 1.2 0 0 1 1.2 1.2v2.1a1.5 1.5 0 0 0 0 2.8v2.1a1.2 1.2 0 0 1-1.2 1.2H4.7a1.2 1.2 0 0 1-1.2-1.2v-2.1a1.5 1.5 0 0 0 0-2.8V6.5Z",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M11.5 6.8v1.2M11.5 9.6v1.2M11.5 12.4v1.1",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
      }),
    ),

  subscriptions: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("circle", {
        cx: "10",
        cy: "10",
        r: "2.4",
        fill: "currentColor",
        fillOpacity: "0.18",
        stroke: "currentColor",
        strokeWidth: "1.45",
      }),
      createElement("path", {
        d: "M15.8 8.3A6.1 6.1 0 0 0 5.1 6.2M4.2 11.7A6.1 6.1 0 0 0 14.9 13.8",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
      }),
      createElement("path", {
        d: "M14.1 8.4h2V6.4M5.9 11.6h-2v2",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
    ),

  software: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M10 4 3.8 7.3 10 10.6l6.2-3.3L10 4Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "m3.8 10.3 6.2 3.3 6.2-3.3M3.8 13.3 10 16.6l6.2-3.3",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
    ),

  hosting: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M6.2 14.5h8.1a3.2 3.2 0 0 0 .4-6.37A4.5 4.5 0 0 0 6.1 7.4a3.1 3.1 0 0 0 .1 7.1Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
    ),

  design: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("rect", {
        x: "4",
        y: "4",
        width: "5",
        height: "5",
        rx: "1.4",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("rect", {
        x: "11",
        y: "4",
        width: "5",
        height: "5",
        rx: "2.5",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("rect", {
        x: "4",
        y: "11",
        width: "5",
        height: "5",
        rx: "2.5",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("rect", {
        x: "11",
        y: "11",
        width: "5",
        height: "5",
        rx: "1.4",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
    ),

  travel: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M16 4 9.5 10.5M16 4l-4.2 12-2.3-5.5L4 8.2 16 4Z",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinejoin: "round",
      }),
    ),

  education: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M10 6.2c-1.5-1.1-3.6-1.4-5.8-1v9.5c2.2-.4 4.3-.1 5.8 1 1.5-1.1 3.6-1.4 5.8-1V5.2c-2.2-.4-4.3-.1-5.8 1Z",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M10 6.2v9.5",
        stroke: "currentColor",
        strokeWidth: "1.5",
      }),
    ),

  supplies: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4.5 7.2 10 4.2l5.5 3v5.6L10 15.8l-5.5-3V7.2Z",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M10 10.2v5.6M4.5 7.2 10 10.2l5.5-3",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinejoin: "round",
      }),
    ),

  services: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("rect", {
        x: "3.8",
        y: "6.8",
        width: "12.4",
        height: "8.8",
        rx: "1.6",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("path", {
        d: "M7.5 6.8V5.5A1.2 1.2 0 0 1 8.7 4.3h2.6a1.2 1.2 0 0 1 1.2 1.2v1.3M3.8 10.6h12.4",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
      }),
    ),

  taxes: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("rect", {
        x: "3.5",
        y: "3.5",
        width: "13",
        height: "13",
        rx: "2.4",
        fill: "currentColor",
        fillOpacity: "0.14",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("path", {
        d: "M7.2 12.8 12.8 7.2",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
      }),
      createElement("circle", { cx: "7.6", cy: "7.6", r: "1.1", fill: "currentColor" }),
      createElement("circle", { cx: "12.4", cy: "12.4", r: "1.1", fill: "currentColor" }),
    ),

  marketing: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4.5 8.5h2.7l6.1-3.2v9.4l-6.1-3.2H4.5a1.2 1.2 0 0 1-1.2-1.2V9.7a1.2 1.2 0 0 1 1.2-1.2Z",
        fill: "currentColor",
        fillOpacity: "0.15",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M6.5 11.5l.9 3.6M15.6 8.2a2.5 2.5 0 0 1 0 3.6",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinecap: "round",
      }),
    ),

  insurance: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M10 3.2 15.6 5.4v4.4c0 3.4-2.3 5.8-5.6 7-3.3-1.2-5.6-3.6-5.6-7V5.4L10 3.2Z",
        fill: "currentColor",
        fillOpacity: "0.14",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M7.6 10.1 9.3 11.8 12.7 8.4",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
    ),

  hardware: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("rect", {
        x: "3.5",
        y: "4.5",
        width: "13",
        height: "9",
        rx: "1.4",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("path", {
        d: "M7.5 16h5M10 13.5V16",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
      }),
    ),

  operations: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M4 6.5h12M4 10h12M4 13.5h12",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
      }),
      createElement("circle", { cx: "7.5", cy: "6.5", r: "1.4", fill: "currentColor" }),
      createElement("circle", { cx: "13", cy: "10", r: "1.4", fill: "currentColor" }),
      createElement("circle", { cx: "8.5", cy: "13.5", r: "1.4", fill: "currentColor" }),
    ),

  income: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("circle", {
        cx: "10",
        cy: "10",
        r: "6.2",
        stroke: "currentColor",
        strokeWidth: "1.6",
      }),
      createElement("path", {
        d: "M10 6.8v6.2M7.4 10.4 10 13l2.6-2.6",
        stroke: "currentColor",
        strokeWidth: "1.6",
        strokeLinecap: "round",
        strokeLinejoin: "round",
      }),
    ),

  default: (svgProps) =>
    createElement(
      "svg",
      svgProps,
      createElement("path", {
        d: "M6 4h8a1.5 1.5 0 0 1 1.5 1.5v10.5l-2.75-1.6L10 16l-2.75-1.6L4.5 16V5.5A1.5 1.5 0 0 1 6 4Z",
        stroke: "currentColor",
        strokeWidth: "1.55",
        strokeLinejoin: "round",
      }),
      createElement("path", {
        d: "M7.5 8h5M7.5 11h3.5",
        stroke: "currentColor",
        strokeWidth: "1.5",
        strokeLinecap: "round",
      }),
    ),
};

export function renderCategoryIconSvg(
  icon: CategoryIconKey,
  size = 18,
  className?: string,
): ReactElement {
  const svgProps: SvgProps = {
    width: size,
    height: size,
    viewBox: "0 0 20 20",
    fill: "none",
    className,
    "aria-hidden": true,
  };
  const render = CATEGORY_ICON_GLYPHS[icon] ?? CATEGORY_ICON_GLYPHS.default;
  return render(svgProps);
}
