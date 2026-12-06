import {errorCodes, isErrorWithCode, pick, types} from '@react-native-documents/picker';

/**
 * THE FILE PICKER, through one door. The phone's is @react-native-documents/picker; it
 * has no Mac side (left out of the Mac build in react-native.config.js), so files.macos.ts
 * offers none and the buttons that need one are not shown there.
 */
export type Picked = {uri: string; name?: string | null; type?: string | null; size?: number | null};

/** Pick files, pictures only when [images]. Undefined where there is no picker. */
export const pickFiles: ((images?: boolean) => Promise<Picked[]>) | undefined = async images =>
  pick({allowMultiSelection: true, type: [images ? types.images : types.allFiles]});

/** Pick one file of any kind. */
export const pickOne: (() => Promise<Picked>) | undefined = async () => (await pick())[0];

/** The person closed the picker without choosing. */
export const isCancel = (e: unknown) => isErrorWithCode(e) && e.code === errorCodes.OPERATION_CANCELED;
