import { HStack, Spacer, Text, VStack } from '@expo/ui/swift-ui';
import {
  containerBackground,
  font,
  foregroundStyle,
  lineLimit,
  widgetURL,
} from '@expo/ui/swift-ui/modifiers';
import { createWidget, type WidgetEnvironment } from 'expo-widgets';
import { PlatformColor } from 'react-native';

import { EMPTY, type WidgetContent } from '@/ambient/widget/content';

// The home-screen widget, the ambient display of the portfolio's state (calm technology, Weiser
// and Brown 1996): its value, its 1-day range and the updates waiting, at a glance and without a
// notification. Its code runs in the widget's own runtime, so everything it uses is declared
// inside it (the 'widget' directive).

const PortfolioWidget = (props: WidgetContent, environment: WidgetEnvironment) => {
  'widget';
  const accent = '#1F6FEB';
  const secondary = { type: 'hierarchical', style: 'secondary' } as const;
  const waiting =
    props.waiting === 0
      ? null
      : props.waiting === 1
        ? '1 update waiting'
        : `${props.waiting} updates waiting`;
  const summary = (
    <VStack alignment="leading" spacing={2}>
      <Text modifiers={[font({ textStyle: 'caption' }), foregroundStyle(secondary)]}>
        Portfolio
      </Text>
      <Text modifiers={[font({ size: 22, weight: 'semibold', design: 'rounded' }), lineLimit(1)]}>
        {props.value}
      </Text>
      <Text modifiers={[font({ textStyle: 'caption2' }), foregroundStyle(secondary), lineLimit(2)]}>
        {props.range}
      </Text>
    </VStack>
  );
  const footer = (
    <VStack alignment="leading" spacing={2}>
      {waiting ? (
        <Text
          modifiers={[font({ textStyle: 'caption', weight: 'semibold' }), foregroundStyle(accent)]}>
          {waiting}
        </Text>
      ) : null}
      <Text modifiers={[font({ textStyle: 'caption2' }), foregroundStyle(secondary), lineLimit(2)]}>
        {waiting ? props.latest : props.next}
      </Text>
    </VStack>
  );
  const modifiers = [
    containerBackground(PlatformColor('systemBackground'), 'widget'),
    widgetURL('disprop://updates'),
  ];
  if (environment.widgetFamily === 'systemMedium') {
    return (
      <HStack alignment="top" spacing={12} modifiers={modifiers}>
        {summary}
        <Spacer />
        <VStack alignment="trailing" spacing={2}>
          {footer}
          <Spacer />
          <Text modifiers={[font({ textStyle: 'caption2' }), foregroundStyle(secondary)]}>
            {props.asOf}
          </Text>
        </VStack>
      </HStack>
    );
  }
  return (
    <VStack alignment="leading" spacing={6} modifiers={modifiers}>
      {summary}
      <Spacer />
      {footer}
    </VStack>
  );
};

export default createWidget('Portfolio', PortfolioWidget, EMPTY);
