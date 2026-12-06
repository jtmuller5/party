// Native modules the tests stand in for. AsyncStorage 3 ships no mock: an in-memory one.
jest.mock('@react-native-async-storage/async-storage', () => {
  const store = new Map();
  return {
    __esModule: true,
    default: {
      getItem: async k => (store.has(k) ? store.get(k) : null),
      setItem: async (k, v) => void store.set(k, v),
      removeItem: async k => void store.delete(k),
    },
  };
});

jest.mock('@react-native-clipboard/clipboard', () => {
  let clip = '';
  return {
    __esModule: true,
    default: {setString: s => void (clip = s), getString: async () => clip},
  };
});

jest.mock('react-native-safe-area-context', () => {
  const mock = require('react-native-safe-area-context/jest/mock');
  return mock.default ?? mock;
});

// The document picker is native: tests pick a fixed file (`global.__pickResult` overrides it).
jest.mock('@react-native-documents/picker', () => ({
  __esModule: true,
  pick: async () => [
    global.__pickResult ?? {uri: 'content://demo/AuthKey.p8', name: 'AuthKey.p8', type: 'application/octet-stream', size: 257, error: null},
  ],
  errorCodes: {OPERATION_CANCELED: 'OPERATION_CANCELED'},
  types: {images: 'image/*', allFiles: '*/*'},
  isErrorWithCode: e => !!e && typeof e === 'object' && 'code' in e,
}));

// A phone's width unless a test says otherwise: the wide layout starts at 600 (src/wide.tsx),
// and Jest's own window is 750 wide.
const {Dimensions} = require('react-native');
const realGet = Dimensions.get.bind(Dimensions);
Dimensions.get = what => (what === 'window' || what === 'screen' ? {width: global.__windowWidth ?? 412, height: 915, scale: 2.625, fontScale: 1} : realGet(what));
