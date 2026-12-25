"use client";

import { Component, type ReactNode } from "react";
import { ErrorState } from "@/components/ui/PagePrimitives";

export class SectionErrorBoundary extends Component<
  { title: string; children: ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return <ErrorState title={this.props.title} description="Resten av siden kan fortsatt brukes." />;
    }
    return this.props.children;
  }
}
