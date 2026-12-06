/**
 * The safe area, through one door. The phone uses react-native-safe-area-context; the
 * Mac has no notch or gesture bar and that library's native side does not build there,
 * so safeArea.macos.tsx answers with zeros and the library is left out of the Mac build
 * (react-native.config.js).
 */
export {SafeAreaProvider, useSafeAreaInsets} from 'react-native-safe-area-context';
