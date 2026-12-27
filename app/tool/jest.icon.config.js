// `npm run icon`: renders the launcher icons (tool/render-icon.run.ts) as a party popper.
const base = require('../jest.config.js');
module.exports = {...base, rootDir: '..', testMatch: ['<rootDir>/tool/render-icon.run.ts'], testPathIgnorePatterns: ['/node_modules/'], testEnvironment: 'node'};
