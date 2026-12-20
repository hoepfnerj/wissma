/** Parameters of a translated text: `t("key", { name: "x" })` replaces `{name}`. */
export type Params = Record<string, string | number | boolean>;

/** A text, or a function of the parameters (plurals etc.). */
export type Entry = string | ((p: Params) => string);

export type Dict = Record<string, Entry>;
