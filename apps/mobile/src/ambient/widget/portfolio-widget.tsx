import type { WidgetContent } from '@/ambient/widget/content';

// Platforms without home-screen widgets, and Jest, use this stand-in; iOS and Android have their
// own files.
const PortfolioWidget = {
  updateSnapshot(_content: WidgetContent): void {},
};

export default PortfolioWidget;
