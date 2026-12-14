import type en from "../../messages/en.json";
import type fr from "../../messages/fr.json";
import type marketingEn from "../../messages/marketing.en.json";
import type marketingFr from "../../messages/marketing.fr.json";

/**
 * A key present in one language and missing in the other fails the type-check,
 * so a screen can never ship showing a raw key to a French reader.
 */
type Same<A, B> = [A] extends [B] ? ([B] extends [A] ? true : never) : never;
export const messagesMatch: Same<typeof en, typeof fr> = true;
export const marketingMessagesMatch: Same<typeof marketingEn, typeof marketingFr> = true;
