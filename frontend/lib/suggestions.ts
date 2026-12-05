import { CircleDollarSign, HeartPulse, PieChart, Plane, ReceiptText, Target, TrendingUp, Wallet } from "lucide-react";

export const QUICK_ACTIONS = [
  { label: "Add a transaction", hint: "Expense, income or investment", prompt: "Add an expense", icon: ReceiptText },
  { label: "Create a financial goal", hint: "House, car, retirement", prompt: "Create a financial goal", icon: Target },
  { label: "Plan a trip or purchase", hint: "Check what you can afford", prompt: "Help me plan a trip", icon: Plane },
  { label: "Analyse my investments", hint: "Allocation and what-ifs", prompt: "Analyse my investment portfolio", icon: PieChart },
  { label: "Explore SIP scenarios", hint: "Compare amounts and returns", prompt: "Explore SIP scenarios", icon: TrendingUp },
  { label: "Analyse my expenses", hint: "Where the money goes", prompt: "Where am I spending the most?", icon: CircleDollarSign },
  { label: "Create a monthly budget", hint: "Set category limits", prompt: "Create a monthly budget", icon: Wallet },
  { label: "Check my financial health", hint: "Savings, cover, net worth", prompt: "Analyse my overall financial health", icon: HeartPulse },
];

export const SECTION_SUGGESTIONS: Record<string, string[]> = {
  "/copilot": ["Calculate my home loan EMI", "Generate my monthly financial report", "Can I buy a laptop worth ₹1 lakh?", "Why did my expenses increase?"],
  "/": ["Analyse my overall financial health", "Generate my monthly financial report", "Am I saving enough?"],
  "/transactions": ["Add an expense of ₹1,500 for dinner", "Find recurring expenses", "Compare my last six months", "Create a monthly budget"],
  "/transactions/import": ["Show my expenses from last month", "Find recurring expenses"],
  "/goals": ["Create a retirement goal", "Help me build an emergency fund of ₹3 lakh", "What happens if I increase my SIP by 10% every year?"],
};
