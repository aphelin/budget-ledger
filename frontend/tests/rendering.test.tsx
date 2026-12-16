import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BudgetPanel } from "@/components/budget-panel";
import { ChatActionCard } from "@/components/dashboard/chat-cards";
import { DateRangePicker } from "@/components/date-range-picker";
import { SettingsPanel } from "@/components/settings-panel";
import { SubscriptionActionCard } from "@/components/subscription-chat-card";
import { resolveTaxonomy } from "@/lib/categories";
import type { CategoryBudget, Overview, ProposedAction } from "@/lib/types";

const overview: Overview = {
  month: "2026-11",
  start_date: "2026-11-01",
  end_date: "2026-11-30",
  currency: "USD",
  income: "0.00",
  expenses: "0.00",
  open_income: "0.00",
  open_expenses: "0.00",
  entries: [],
};

function buttonTag(markup: string, label: string): string {
  const match = markup.match(new RegExp(`<button[^>]*>(?:(?!</button>).)*${label}(?:(?!</button>).)*</button>`, "s"));
  if (!match) throw new Error(`No button labelled ${label}`);
  return match[0].slice(0, match[0].indexOf(">") + 1);
}

function renderBudgets(budgets: CategoryBudget[] | null) {
  return renderToStaticMarkup(
    <BudgetPanel
      overview={overview}
      budgets={budgets}
      selectedCategory={null}
      onSelectCategory={() => {}}
      onSaveBudgets={async () => {}}
    />,
  );
}

describe("BudgetPanel", () => {
  it("locks editing until the saved budgets have loaded", () => {
    expect(buttonTag(renderBudgets(null), "Manage budgets")).toContain("disabled");
    expect(buttonTag(renderBudgets(null), "Set up budgets")).toContain("disabled");
  });

  it("allows editing once the saved budgets are known", () => {
    expect(buttonTag(renderBudgets([]), "Manage budgets")).not.toContain("disabled");
    expect(buttonTag(renderBudgets([]), "Set up budgets")).not.toContain("disabled");
  });
});

describe("SettingsPanel", () => {
  function renderSettings(taxonomyLoaded: boolean) {
    return renderToStaticMarkup(
      <SettingsPanel
        taxonomy={resolveTaxonomy(null)}
        isCustom={false}
        taxonomyLoaded={taxonomyLoaded}
        currency="USD"
        onSaveTaxonomy={async () => {}}
        onResetTaxonomy={async () => {}}
      />,
    );
  }

  it("locks category edits until the saved taxonomy has loaded", () => {
    expect(buttonTag(renderSettings(false), "New main category")).toContain("disabled");
    expect(buttonTag(renderSettings(true), "New main category")).not.toContain("disabled");
  });
});

describe("DateRangePicker", () => {
  it("has no hidden month input, only the visible period trigger", () => {
    const markup = renderToStaticMarkup(
      <DateRangePicker
        period={{ mode: "month", month: "2026-05" }}
        monthValid
        recordedMonths={[]}
        onChangePeriod={() => {}}
      />,
    );
    expect(markup).not.toContain('type="month"');
    expect(markup).not.toContain('tabindex="-1"');
    expect(buttonTag(markup, "May 2026")).toContain('aria-haspopup="dialog"');
  });
});

describe("Copilot action cards", () => {
  const setBudget: ProposedAction = {
    action_type: "set_budget",
    label: "Set fuel budget to $200.00",
    category: "fuel",
    monthly_limit: "200.00",
  };
  const createEntry: ProposedAction = {
    action_type: "create_entry",
    label: "Add coffee",
    counterparty: "Cafe",
    amount: "4.50",
  };
  const createSubscription: ProposedAction = {
    action_type: "create_subscription",
    label: "Schedule Netflix",
    counterparty: "Netflix",
    amount: "17.99",
    cadence_unit: "month",
  };

  function renderActionCard(actions: ProposedAction[], budgetsLoaded: boolean) {
    return renderToStaticMarkup(
      <ChatActionCard
        msgId="m1"
        batch={{ actions, status: "pending" }}
        currency="USD"
        budgetsLoaded={budgetsLoaded}
        onApply={async () => {}}
        onCancel={() => {}}
      />,
    );
  }

  function renderSubscriptionCard(actions: ProposedAction[], budgetsLoaded: boolean) {
    return renderToStaticMarkup(
      <SubscriptionActionCard
        msgId="m1"
        batch={{ actions, status: "pending" }}
        currency="USD"
        budgetsLoaded={budgetsLoaded}
        onApply={async () => {}}
        onCancel={() => {}}
      />,
    );
  }

  it("keeps a budget change unconfirmable until the saved budgets have loaded", () => {
    const single = buttonTag(renderActionCard([setBudget], false), "Confirm budget");
    expect(single).toContain("disabled");
    expect(single).toContain('title="Your saved budgets have not loaded yet.');
    expect(buttonTag(renderActionCard([createEntry, setBudget], false), "Confirm all")).toContain(
      "disabled",
    );
    expect(
      buttonTag(renderSubscriptionCard([createSubscription, setBudget], false), "Confirm all"),
    ).toContain("disabled");
    expect(buttonTag(renderActionCard([setBudget], false), "Cancel")).not.toContain("disabled");
  });

  it("leaves other batches, and budget changes once loaded, confirmable", () => {
    expect(buttonTag(renderActionCard([createEntry], false), "Confirm &amp; add")).not.toContain(
      "disabled",
    );
    expect(buttonTag(renderActionCard([setBudget], true), "Confirm budget")).not.toContain(
      "disabled",
    );
    expect(
      buttonTag(renderSubscriptionCard([createSubscription], false), "Confirm subscription"),
    ).not.toContain("disabled");
  });
});
