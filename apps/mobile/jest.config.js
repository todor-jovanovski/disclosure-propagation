module.exports = {
  preset: 'jest-expo',
  setupFiles: ['<rootDir>/jest.setup.js'],
  // A screen's first render loads React Native's lazily required modules, transformed on the spot
  // when the cache is cold, as on CI: about 2 s alone, over Jest's default 5 s under load.
  testTimeout: 20000,
};
