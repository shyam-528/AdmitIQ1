export default function HomePage() {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-border border-b">
        <div className="mx-auto flex w-full max-w-5xl items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <span className="text-title font-semibold">AdmitIQ</span>
          <span className="text-caption text-muted-foreground">Phase 1 · foundation</span>
        </div>
      </header>
      <main
        id="main-content"
        className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center gap-4 px-4 py-16 sm:px-6"
      >
        <h1 className="text-display font-semibold">AdmitIQ</h1>
        <p className="text-body text-muted-foreground max-w-2xl">
          Find colleges and courses you can realistically get into, using verified admission data.
        </p>
      </main>
    </div>
  );
}
