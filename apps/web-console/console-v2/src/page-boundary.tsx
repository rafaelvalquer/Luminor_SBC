import { Component, type ReactNode } from "react";
import { Button } from "./design/controls";
import { Panel, ResourceState } from "./design/operations";

export class PageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return <Panel title="Página indisponível">
      <ResourceState state="error" message="Abra outra página ou recarregue o console para obter a versão atual." />
      <div className="inline"><Button onClick={() => window.location.reload()}>Recarregar console</Button>
        <a href="#/overview">Ir para a visão geral</a></div>
    </Panel>;
  }
}
