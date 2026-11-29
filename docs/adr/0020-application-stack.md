# Application stack: FastAPI with generated clients, an Expo mobile app and a Vite React web app

The API is FastAPI with Pydantic models, so the domain types are defined once in Python and its OpenAPI schema generates the typed TypeScript client both apps use.
The mobile app is Expo (React Native, TypeScript) with a one-hop graph drawn in react-native-skia; the web app is a Vite and React single-page app (TanStack Router and Query) with Sigma.js and graphology for the network explorer and Apache ECharts for Impact ranges and calibration views.
A shared TypeScript package holds the generated client, types, formatting and the product-language display rules.

## Considered Options

- One universal Expo app for mobile and web: rejected because the mobile and web interfaces are deliberately different and the web explorer needs WebGL graph rendering that React Native for web handles poorly.
- Flutter: rejected because it would put the web app in a second language.
- Next.js for the web: rejected because a single-user internal tool needs no server-side rendering.
- Cytoscape.js for the explorer: richer layouts but slower at thousands of nodes.

## Consequences

The monorepo adds `packages/shared/`, with pnpm workspaces for TypeScript and uv for Python.
