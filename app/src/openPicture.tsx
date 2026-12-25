import React, {useEffect} from 'react';

import {PicturesScreen} from './competitions/ZoomImage';
import {useNav} from './nav';

type Image = {uri: string; headers?: Record<string, string>};

let open: ((image: Image) => void) | null = null;

/** A picture in a chat, tapped: full screen, to zoom and pan. */
export const openPicture = (image: Image) => open?.(image);

/** Once, in the page under all others: the chat's services are made outside the navigator. */
export function usePictureOpener() {
  const {push} = useNav();
  useEffect(() => {
    open = image => push('picture', () => <PicturesScreen pictures={[{key: image.uri, name: 'Picture', source: image}]} index={0} />);
    return () => {
      open = null;
    };
  }, [push]);
}
