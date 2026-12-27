import {DeviceEventEmitter, findNodeHandle, NativeModules, Platform, Share} from 'react-native';
import Clipboard from '@react-native-clipboard/clipboard';
import type {Attachment, ChatServices} from 'chatkit';
import {micListen, pickPhotos} from 'chatkit-mic';

import {toast} from './components/Toast';
import {openPicture} from './openPicture';
import {pickFiles, type Picked} from './files';

/**
 * WHAT PARTY LENDS THE SHARED CHAT (chatkit), which has no native code of its own: the
 * clipboard, sharing, the phone's picker for pictures and for files, and the pictures a
 * keyboard puts into the text box. A service left out is a button the chat does not show.
 */

const staged = (f: Picked): Attachment => ({
  kind: (f.type ?? '').startsWith('image/') ? 'image' : 'file',
  uri: f.uri,
  name: f.name ?? 'file',
  mime: f.type ?? undefined,
  size: f.size ?? undefined,
});

const picker = (images: boolean) => {
  const pickNow = pickFiles;
  return pickNow ? async () => (await pickNow(images)).map(staged) : undefined;
};

type Received = {tag: number; items: {uri: string; name: string; mime: string; size: number}[]};

/**
 * A screenshot tapped on the keyboard's strip, a GIF, a sticker: Android hands those to
 * the text box, and React Native's TextInput refuses them. The app's ReceiveContent
 * module (ReceiveContent.kt) accepts them on the composer's input and sends them here.
 */
const receiveContent: ChatServices['receiveContent'] =
  Platform.OS === 'android' && NativeModules.ReceiveContent
    ? (input, add) => {
        const tag = findNodeHandle(input as Parameters<typeof findNodeHandle>[0]);
        if (tag == null) return () => {};
        NativeModules.ReceiveContent.watch(tag);
        const sub = DeviceEventEmitter.addListener('ReceiveContent', (e: Received) => {
          if (e.tag === tag) add(e.items.map(i => staged({uri: i.uri, name: i.name, type: i.mime, size: i.size})));
        });
        return () => {
          sub.remove();
          NativeModules.ReceiveContent.unwatch(tag);
        };
      }
    : undefined;

export const CHAT_SERVICES: ChatServices = {
  copy: text => {
    Clipboard.setString(text);
    toast('Copied');
  },
  share: text => {
    Share.share({message: text}).catch(() => {});
  },
  // The phone's photo picker; the file browser only where that is missing.
  pickImages: pickPhotos ?? picker(true),
  pickFiles: picker(false),
  receiveContent,
  openImage: openPicture,
};

/**
 * The chat's services with the mic in the text box (2026-12-20), when the server names a
 * transcriber (`dictation` in its config) and the phone has a microphone (Android). One
 * object per address, so the chat is not drawn again on every settings read.
 */
const withMic = new Map<string, ChatServices>();
export function chatServices(dictationUrl?: string): ChatServices {
  const listen = dictationUrl ? micListen(dictationUrl) : undefined;
  if (!listen || !dictationUrl) return CHAT_SERVICES;
  let s = withMic.get(dictationUrl);
  if (!s) withMic.set(dictationUrl, (s = {...CHAT_SERVICES, listen}));
  return s;
}
