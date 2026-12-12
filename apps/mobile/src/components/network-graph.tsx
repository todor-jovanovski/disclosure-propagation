import { companySymbol, type Company } from '@disprop/shared';
import { Canvas, DashPathEffect, Line, vec } from '@shopify/react-native-skia';
import { useState } from 'react';
import { Pressable, StyleSheet, View, type LayoutChangeEvent } from 'react-native';

import { Monogram } from '@/components/monogram';
import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export type GraphNeighbor = {
  company: Company;
  // How strongly it is tied to the center, from 0 to 1: drawn closer and with a thicker line.
  strength: number;
  // A short label on its line, such as the strength itself.
  caption: string;
};

const HEIGHT = 320;
const CENTER = 56;
const NODE = 44;
const CAPTION = { width: 44, height: 20 };
// The weakest neighbor stands at the full reach, the strongest this much closer.
const PULL = 0.3;

/** A company with its neighbors around it, the stronger ones closer and on thicker lines. The lines
 * are dashed, a statistical tie rather than a company link, which the one-hop graph of Links will
 * draw solid. Tapping a company opens it. */
export function NetworkGraph({
  center,
  neighbors,
  onPress,
}: {
  center: Company;
  neighbors: GraphNeighbor[];
  onPress: (company: Company) => void;
}) {
  const theme = useTheme();
  const [width, setWidth] = useState(0);
  const middle = { x: width / 2, y: HEIGHT / 2 };
  // An ellipse that uses the card's width.
  const reach = { x: width / 2 - NODE / 2 - Spacing.three, y: HEIGHT / 2 - NODE / 2 - Spacing.two };
  const strengths = neighbors.map((neighbor) => neighbor.strength);
  const weakest = Math.min(...strengths);
  const strongest = Math.max(...strengths);
  const placed = neighbors.map((neighbor, index) => {
    const relative =
      strongest > weakest ? (neighbor.strength - weakest) / (strongest - weakest) : 0.5;
    const distance = 1 - PULL * relative;
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / neighbors.length;
    const direction = { x: Math.cos(angle), y: Math.sin(angle) };
    const node = {
      x: middle.x + reach.x * distance * direction.x,
      y: middle.y + reach.y * distance * direction.y,
    };
    // The caption sits halfway between the two marks' edges.
    const length = Math.hypot(node.x - middle.x, node.y - middle.y);
    const along = (CENTER / 2 + (length - NODE / 2)) / 2 / length;
    return {
      ...neighbor,
      ...node,
      label: {
        x: middle.x + (node.x - middle.x) * along,
        y: middle.y + (node.y - middle.y) * along,
      },
    };
  });

  return (
    <View
      style={styles.graph}
      onLayout={(event: LayoutChangeEvent) => setWidth(event.nativeEvent.layout.width)}>
      {width > 0 ? (
        <>
          <Canvas style={StyleSheet.absoluteFill}>
            {placed.map((node) => (
              <Line
                key={node.company.cik}
                p1={vec(middle.x, middle.y)}
                p2={vec(node.x, node.y)}
                color={theme.movesWith}
                strokeWidth={1 + 4 * node.strength}
                strokeCap="round">
                <DashPathEffect intervals={[6, 5]} />
              </Line>
            ))}
          </Canvas>
          {placed.map((node) => (
            <View
              key={`caption-${node.company.cik}`}
              pointerEvents="none"
              style={[
                styles.caption,
                {
                  left: node.label.x - CAPTION.width / 2,
                  top: node.label.y - CAPTION.height / 2,
                  backgroundColor: theme.backgroundElement,
                  borderColor: theme.separator,
                },
              ]}>
              <ThemedText type="caption" themeColor="textSecondary" numeric>
                {node.caption}
              </ThemedText>
            </View>
          ))}
          <View
            style={[styles.node, { left: middle.x - CENTER / 2, top: middle.y - CENTER / 2 }]}
            accessibilityLabel={companySymbol(center)}>
            <Monogram company={center} size={CENTER} />
          </View>
          {placed.map((node) => (
            <Pressable
              key={`node-${node.company.cik}`}
              accessibilityRole="button"
              accessibilityLabel={`${companySymbol(node.company)}, ${node.caption}`}
              onPress={() => onPress(node.company)}
              hitSlop={8}
              style={({ pressed }) => [
                styles.node,
                { left: node.x - NODE / 2, top: node.y - NODE / 2, opacity: pressed ? 0.6 : 1 },
              ]}>
              <Monogram company={node.company} size={NODE} />
            </Pressable>
          ))}
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  graph: { height: HEIGHT },
  node: { position: 'absolute' },
  caption: {
    position: 'absolute',
    width: CAPTION.width,
    height: CAPTION.height,
    justifyContent: 'center',
    alignItems: 'center',
    borderRadius: Radius.pill,
    borderWidth: StyleSheet.hairlineWidth,
  },
});
