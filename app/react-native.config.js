// react-native-safe-area-context's native side does not build for macOS (Fabric); the
// Mac uses src/safeArea.macos.tsx instead, so it is kept out of the Mac's pods. (ios too:
// the Mac's autolinking falls back to a library's ios entry, and there is no iOS app.)
module.exports = {
  dependencies: {
    'react-native-safe-area-context': {platforms: {macos: null, ios: null}},
    // The file picker, for the phone's chat attachments (src/pickFiles.ts). Not on the Mac.
    '@react-native-documents/picker': {platforms: {macos: null, ios: null}},
  },
};
