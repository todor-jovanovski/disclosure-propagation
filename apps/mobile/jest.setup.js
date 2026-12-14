/* global jest */
// Skia needs its native module, so under Jest its canvas draws nothing: the tests check what the
// screens say, and the drawing is checked on a device.
jest.mock('@shopify/react-native-skia', () => {
  const nothing = () => null;
  const builder = () => {
    const chain = new Proxy(
      {},
      { get: (_, method) => (method === 'build' || method === 'detach' ? () => ({}) : () => chain) }
    );
    return chain;
  };
  return {
    Canvas: nothing,
    Circle: nothing,
    DashPathEffect: nothing,
    Line: nothing,
    LinearGradient: nothing,
    Path: nothing,
    Skia: { PathBuilder: { Make: builder, MakeFromPath: builder } },
    vec: (x, y) => ({ x, y }),
  };
});
