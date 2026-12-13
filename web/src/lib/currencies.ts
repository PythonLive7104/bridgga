/**
 * The currencies money can be kept in (PRD section 72).
 *
 * Mirrors `backend/apps/common/currencies.py`, which is the one that decides:
 * the server refuses anything not on its list. This copy only fills the picker.
 */
export const CURRENCIES: { code: string; name: string }[] = [
  { code: "NGN", name: "Nigerian naira" },
  { code: "KES", name: "Kenyan shilling" },
  { code: "GHS", name: "Ghanaian cedi" },
  { code: "ZAR", name: "South African rand" },
  { code: "EGP", name: "Egyptian pound" },
  { code: "RWF", name: "Rwandan franc" },
  { code: "UGX", name: "Ugandan shilling" },
  { code: "TZS", name: "Tanzanian shilling" },
  { code: "XOF", name: "West African CFA franc" },
  { code: "USD", name: "US dollar" },
  { code: "EUR", name: "Euro" },
  { code: "GBP", name: "Pound sterling" },
];
