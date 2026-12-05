# Application stack: FastAPI with a generated client and one cross-platform Expo app

The API is FastAPI with Pydantic models, so the domain types are defined once in Python and its OpenAPI schema generates the typed TypeScript client.
The app is one Expo code base (React Native, TypeScript) for iOS and Android, with the one-hop graph drawn in react-native-skia; context sensing for delivery (the Ambient Intelligence component) uses Expo's sensor, location, calendar, notification and background-task modules on the device.
A shared TypeScript package holds the generated client, types, formatting and the product-language display rules, ready for a later web app.

## Considered Options

- Flutter: equally cross-platform, but it puts the client in a second language with no types shared with a later web app.
- Native Kotlin and Swift apps: two code bases.
- A separate web app (Vite and React with Sigma.js and Apache ECharts) for the network explorer, methodology views, adjudication and the Scenario explorer: deferred by [ADR-0022](0022-lean-scope.md); the shared package keeps it addable.
- One universal Expo app for mobile and web: rejected for the later web app, because the web explorer needs WebGL graph rendering that React Native for web handles poorly.

## Consequences

pnpm workspaces hold `apps/mobile/` and `packages/shared/`.
