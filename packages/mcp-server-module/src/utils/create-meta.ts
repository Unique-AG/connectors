import { ASKS_CONFIRMATION_META_KEY } from './confirm-write';

export const createMeta = (input: {
  icon?: string;
  systemPrompt?: string;
  userPrompt?: string;
  toolFormatInformation?: string;
  category?: string;
  asksConfirmation?: boolean;
}): Record<string, string | boolean> => {
  const output: Record<string, string | boolean> = {};
  if (input.icon) {
    output['unique.app/icon'] = input.icon;
  }
  if (input.category) {
    output['unique.app/category'] = input.category;
  }
  if (input.systemPrompt) {
    output['unique.app/system-prompt'] = input.systemPrompt;
  }
  if (input.userPrompt) {
    output['unique.app/user-prompt'] = input.userPrompt;
  }
  if (input.toolFormatInformation) {
    output['unique.app/tool-format-information'] = input.toolFormatInformation;
  }
  if (input.asksConfirmation) {
    output[ASKS_CONFIRMATION_META_KEY] = true;
  }
  return output;
};
