import { Column, Spacer, Text } from '@expo/ui/jetpack-compose';
import {
  background,
  fillMaxSize,
  height,
  openURL,
  paddingAll,
} from '@expo/ui/jetpack-compose/modifiers';
import { createWidget, type WidgetEnvironment } from 'expo-widgets';

import { EMPTY, type WidgetContent } from '@/ambient/widget/content';

// The home-screen widget on Android, with the iOS widget's content (portfolio-widget.ios.tsx),
// from the components Android widgets support.

const PortfolioWidget = (props: WidgetContent, environment: WidgetEnvironment) => {
  'widget';
  const dark = environment.colorScheme === 'dark';
  const primary = dark ? '#F2F4F7' : '#0B1220';
  const secondary = dark ? '#9AA4B2' : '#5B6472';
  const waiting =
    props.waiting === 0
      ? null
      : props.waiting === 1
        ? '1 update waiting'
        : `${props.waiting} updates waiting`;
  return (
    <Column
      modifiers={[
        fillMaxSize(),
        background(dark ? '#111827' : '#FFFFFF'),
        paddingAll(14),
        openURL('disprop://updates'),
      ]}>
      <Text color={secondary} style={{ fontSize: 12 }}>
        Portfolio
      </Text>
      <Text color={primary} maxLines={1} style={{ fontSize: 22, fontWeight: '600' }}>
        {props.value}
      </Text>
      <Text color={secondary} maxLines={2} style={{ fontSize: 11 }}>
        {props.range}
      </Text>
      {/* A Spacer without a size takes the rest of the widget and hides what follows it. */}
      <Spacer modifiers={[height(10)]} />
      {waiting ? (
        <Text color="#1F6FEB" style={{ fontSize: 12, fontWeight: '600' }}>
          {waiting}
        </Text>
      ) : null}
      <Text color={secondary} maxLines={2} style={{ fontSize: 11 }}>
        {waiting ? props.latest : props.next}
      </Text>
    </Column>
  );
};

export default createWidget('Portfolio', PortfolioWidget, EMPTY);
