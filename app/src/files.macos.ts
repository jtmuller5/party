/**
 * The Mac has no file picker here yet (see files.ts), so the chat's + and a drop card's
 * Choose a file are not shown. A .ts file like files.ts: Metro tries every `.ts` name
 * before any `.tsx`.
 */
export type Picked = {uri: string; name?: string | null; type?: string | null; size?: number | null};

export const pickFiles: ((images?: boolean) => Promise<Picked[]>) | undefined = undefined;
export const pickOne: (() => Promise<Picked>) | undefined = undefined;
export const isCancel = (_e: unknown) => false;
