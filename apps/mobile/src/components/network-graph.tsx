import { companySymbol, type Company } from '@disprop/shared';
import { Canvas, DashPathEffect, Line, vec } from '@shopify/react-native-skia';
import { useState } from 'react';
import { Pressable, StyleSheet, View, type LayoutChangeEvent } from 'react-native';

import { Monogram, NameMark } from '@/components/monogram';
import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export type GraphNode = {
  key: string;
  // A Listed firm, drawn as its monogram and opened when tapped; an External entity has none.
  company: Company | null;
  name: string;
  // How strongly it is tied to the center, from 0 to 1: drawn closer and with a thicker line.
  strength: number;
  // A short label on its line, such as the strength itself, or none.
  caption?: string;
  color: string;
};

const HEIGHT = 320;
const CENTER = 56;
const NODE = 44;
const CAPTION = { width: 44, height: 20 };
// The weakest neighbor stands at the full reach, the strongest this much closer.
const PULL = 0.3;

/** A company with its neighbors around it, the stronger ones closer and on thicker lines in each
 * neighbor's color. Links are drawn solid; a statistical tie, such as moving with, is dashed.
 * Tapping a Listed firm opens it. */
export function NetworkGraph({
  center,
  nodes,
  line,
  onPress,
}: {
  center: Company;
  nodes: GraphNode[];
  line: 'solid' | 'dashed';
  onPress: (company: Company) => void;
}) {
  const theme = useTheme();
  const [width, setWidth] = useState(0);
  const middle = { x: width / 2, y: HEIGHT / 2 };
  // An ellipse that uses the card's width.
  const reach = { x: width / 2 - NODE / 2 - Spacing.three, y: HEIGHT / 2 - NODE / 2 - Spacing.two };
  const strengths = nodes.map((node) => node.strength);
  const weakest = Math.min(...strengths);
  const strongest = Math.max(...strengths);
  const placed = nodes.map((node, index) => {
    const relative = strongest > weakest ? (node.strength - weakest) / (strongest - weakest) : 0.5;
    const distance = 1 - PULL * relative;
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / nodes.length;
    const direction = { x: Math.cos(angle), y: Math.sin(angle) };
    const point = {
      x: middle.x + reach.x * distance * direction.x,
      y: middle.y + reach.y * distance * direction.y,
    };
    // The caption sits halfway between the two marks' edges.
    const length = Math.hypot(point.x - middle.x, point.y - middle.y);
    const along = (CENTER / 2 + (length - NODE / 2)) / 2 / length;
    return {
      ...node,
      ...point,
      label: {
        x: middle.x + (point.x - middle.x) * along,
        y: middle.y + (point.y - middle.y) * along,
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
                key={node.key}
                p1={vec(middle.x, middle.y)}
                p2={vec(node.x, node.y)}
                color={node.color}
                strokeWidth={1 + 4 * node.strength}
                strokeCap="round">
                {line === 'dashed' ? <DashPathEffect intervals={[6, 5]} /> : null}
              </Line>
            ))}
          </Canvas>
          {placed.map((node) =>
            node.caption ? (
              <View
                key={`caption-${node.key}`}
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
            ) : null
          )}
          <View
            style={[styles.node, { left: middle.x - CENTER / 2, top: middle.y - CENTER / 2 }]}
            accessibilityLabel={companySymbol(center)}>
            <Monogram company={center} size={CENTER} />
          </View>
          {placed.map((node) => {
            const position = { left: node.x - NODE / 2, top: node.y - NODE / 2 };
            const label = [node.company ? companySymbol(node.company) : node.name, node.caption]
              .filter(Boolean)
              .join(', ');
            const company = node.company;
            if (!company) {
              return (
                <View
                  key={`node-${node.key}`}
                  accessibilityLabel={label}
                  style={[styles.node, position]}>
                  <NameMark name={node.name} size={NODE} />
                </View>
              );
            }
            return (
              <Pressable
                key={`node-${node.key}`}
                accessibilityRole="button"
                accessibilityLabel={label}
                onPress={() => onPress(company)}
                hitSlop={8}
                style={({ pressed }) => [styles.node, position, { opacity: pressed ? 0.6 : 1 }]}>
                <Monogram company={company} size={NODE} />
              </Pressable>
            );
          })}
        </>
      ) : null}
    </View>
  );
}

/** What the colors of a graph's lines stand for. */
export function GraphLegend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <View style={styles.legend}>
      {items.map((item) => (
        <View key={item.label} style={styles.legendItem}>
          <View style={[styles.swatch, { backgroundColor: item.color }]} />
          <ThemedText type="caption" themeColor="textSecondary">
            {item.label}
          </ThemedText>
        </View>
      ))}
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
  legend: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: Spacing.three,
    paddingHorizontal: Spacing.three,
    paddingBottom: Spacing.three,
  },
  legendItem: { flexDirection: 'row', alignItems: 'center', gap: Spacing.one + Spacing.half },
  swatch: { width: 14, height: 3, borderRadius: 1.5 },
});
