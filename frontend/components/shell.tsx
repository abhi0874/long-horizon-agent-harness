"use client";
import {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useId,
    useLayoutEffect,
    useRef,
    useState,
} from "react";
import {
    BookOpen,
    FolderOpen,
    Layers,
    List,
    LayoutDashboard,
    SquarePen,
    Settings as SettingsIcon,
    Activity,
    History,
    Cpu,
    PanelLeftClose,
    PanelLeftOpen,
    Command,
    Search,
    Menu,
    X,
    Monitor,
    ArrowUpRight,
    LogOut,
} from "lucide-react";
import { Button } from "./ui/button";
import { compactPreference, sidebarKey } from "../lib/preferences";
const destinations = [
    { id: "overview", label: "Overview", icon: LayoutDashboard },
    { id: "composer", label: "Task composer", icon: SquarePen },
    { id: "activity", label: "Execution activity", icon: Activity },
    { id: "runs", label: "Recent runs", icon: History },
    { id: "history", label: "Run history", icon: List },
    { id: "artifacts", label: "Artifact viewer", icon: FolderOpen },
    { id: "memory", label: "Memory explorer", icon: Layers },
    { id: "replay", label: "Replay & trace", icon: BookOpen },
    { id: "providers", label: "Provider health", icon: Cpu },
    { id: "settings", label: "Settings", icon: SettingsIcon },
];
type PaletteAction = { id: string; label: string; review: () => void };
const CommandRegistry = createContext<
    ((source: string, actions: PaletteAction[]) => void) | null
>(null);

// Each command opens the same review owned by its run and committed revision.
export function useRunCommands(actions: PaletteAction[]) {
    const publish = useContext(CommandRegistry),
        source = useId();
    useLayoutEffect(() => {
        publish?.(source, actions);
    });
    useLayoutEffect(() => () => publish?.(source, []), [publish, source]);
}
export function Mark() {
    return (
        <span className="mark" aria-hidden="true">
            <i />
            <b />
        </span>
    );
}
export function Modal({
    title,
    close,
    children,
    sheet,
    returnTo,
}: {
    title: string;
    sheet?: boolean;
    returnTo?: HTMLElement | null;
    close: () => void;
    children: React.ReactNode;
}) {
    const ref = useRef<HTMLDialogElement>(null);
    useEffect(() => {
        const opener = returnTo ?? document.activeElement;
        const dialog = ref.current!;
        dialog.showModal();
        dialog.querySelector<HTMLElement>("[data-review-intro]")?.focus();
        return () => {
            dialog.close();
            if (opener instanceof HTMLElement) opener.focus();
        };
    }, [returnTo]);
    return (
        <dialog
            ref={ref}
            className={sheet ? "inspection-sheet" : undefined}
            onCancel={(e) => {
                e.preventDefault();
                close();
            }}
            aria-label={title}
            onClick={(e) => {
                if (e.target === e.currentTarget) close();
            }}
        >
            <div className="modal-head">
                <h2>{title}</h2>
                <button aria-label="Close dialog" onClick={close}>
                    <X />
                </button>
            </div>
            {children}
        </dialog>
    );
}
export function Shell({
    children,
    connected,
    onLogout,
    asOf,
    page,
    navigate,
    connectionLabel,
    authenticated,
}: {
    children: React.ReactNode;
    connected: boolean;
    authenticated: boolean;
    asOf?: string;
    page: string;
    navigate: (next: string) => void;
    connectionLabel: string;
    onLogout: () => void;
}) {
    const [compact, setCompact] = useState(false),
        [modal, setModal] = useState(""),
        [query, setQuery] = useState(""),
        [active, setActive] = useState(0),
        [section, setSection] = useState("overview");
    const registry = useRef(new Map<string, PaletteAction[]>());
    const [availableActions, setAvailable] = useState<
        Pick<PaletteAction, "id" | "label">[]
    >([]);
    const publish = useCallback((source: string, actions: PaletteAction[]) => {
        const previous = registry.current.get(source) ?? [];
        if (actions.length) registry.current.set(source, actions);
        else registry.current.delete(source);
        if (
            previous.length !== actions.length ||
            previous.some(
                (item, i) =>
                    item.id !== actions[i]?.id ||
                    item.label !== actions[i]?.label,
            )
        )
            setAvailable(
                Array.from(registry.current.values())
                    .flat()
                    .map(({ id, label }) => ({ id, label })),
            );
    }, []);
    const openPalette = () => {
        setQuery("");
        setActive(0);
        setModal("palette");
    };
    useEffect(() => {
        function key(e: KeyboardEvent) {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
                if (document.querySelector("dialog[open]")) return;
                e.preventDefault();
                openPalette();
            }
        }
        window.addEventListener("keydown", key);
        return () => window.removeEventListener("keydown", key);
    }, []);
    useEffect(() => {
        document.title = page + " · Horizon";
    }, [page]);
    useEffect(() => {
        const frame = requestAnimationFrame(() => {
            try {
                setCompact(compactPreference(localStorage.getItem(sidebarKey)));
            } catch {
                /* Storage may be disabled. */
            }
        });
        return () => cancelAnimationFrame(frame);
    }, []);
    function toggleWidth() {
        const next = !compact;
        setCompact(next);
        try {
            localStorage.setItem(sidebarKey, next ? "compact" : "expanded");
        } catch {
            /* Current tab still updates. */
        }
    }
    function go(id: string) {
        setModal("");
        setSection(id);
        if (
            [
                "composer",
                "history",
                "artifacts",
                "memory",
                "replay",
                "settings",
            ].includes(id)
        ) {
            navigate(id);
            return;
        }
        if (page !== "Overview") navigate("overview");
        requestAnimationFrame(() => {
            const target = document.getElementById(id);
            target?.focus({ preventScroll: true });
            target?.scrollIntoView({ block: "nearest" });
        });
    }
    const [dismissed, setDismissed] = useState("");
    const commands = authenticated && connected ? availableActions : [];
    const choices = [
        ...destinations,
        ...commands.map(({ id, label }) => ({ id, label, icon: Command })),
    ].filter((d) => d.label.toLowerCase().includes(query.toLowerCase()));
    useEffect(() => {
        if (modal === "palette")
            document
                .getElementById("choice-" + active)
                ?.scrollIntoView({ block: "nearest" });
    }, [modal, active]);
    function choose(id: string) {
        if (destinations.some((d) => d.id === id)) {
            go(id);
            return;
        }
        if (!authenticated || !connected) return;
        const command = Array.from(registry.current.values())
            .flat()
            .find((c) => c.id === id);
        setModal("");
        command?.review();
    }
    const nav = (
        <nav aria-label="Workspace navigation">
            {destinations.map(({ id, label, icon: Icon }) => (
                <button
                    key={id}
                    onClick={() => go(id)}
                    aria-current={
                        (
                            page === "Task composer"
                                ? id === "composer"
                                : page === label ||
                                  (page === "Overview" && section === id)
                        )
                            ? "location"
                            : undefined
                    }
                    aria-label={label}
                    onFocus={() => setDismissed("")}
                    onMouseEnter={() => setDismissed("")}
                    onKeyDown={(e) => {
                        if (e.key === "Escape") setDismissed(id);
                    }}
                >
                    <Icon />
                    <span>{label}</span>
                    {dismissed !== id && (
                        <em className="navtip" role="tooltip">
                            {label}
                        </em>
                    )}
                </button>
            ))}
        </nav>
    );
    return (
        <div className={"shell " + (compact ? "compact" : "")}>
            <a className="skip" href="#overview">
                Skip to main content
            </a>
            <aside>
                <div className="brand">
                    <Mark />
                    <span>Horizon</span>
                </div>
                {nav}
                <div className="rail-foot">
                    <button
                        aria-label={
                            compact ? "Expand sidebar" : "Collapse sidebar"
                        }
                        onClick={toggleWidth}
                    >
                        {compact ? <PanelLeftOpen /> : <PanelLeftClose />}
                        <span>
                            {compact ? "Expand sidebar" : "Collapse sidebar"}
                        </span>
                    </button>
                    <div className="local">
                        <Monitor />
                        <span>Local workspace</span>
                    </div>
                </div>
            </aside>
            <main>
                <header>
                    <button
                        className="mobile-menu"
                        aria-label="Open navigation"
                        onClick={() => setModal("nav")}
                    >
                        <Menu />
                    </button>
                    <div className="crumb">
                        Workspace <b>/</b> <strong>{page}</strong>
                    </div>
                    <button
                        className="command"
                        aria-label="Commands ⌘ K"
                        aria-keyshortcuts="Control+K Meta+K"
                        onClick={openPalette}
                    >
                        <Search />
                        <span>Commands</span>
                        <kbd>⌘ K</kbd>
                    </button>
                </header>
                <div className="heading">
                    <div>
                        <div className="eyeline">
                            <span className="shortline" />
                            {asOf
                                ? new Intl.DateTimeFormat("en-GB", {
                                      weekday: "short",
                                      day: "numeric",
                                      month: "long",
                                      timeZone: "UTC",
                                  })
                                      .format(Number(BigInt(asOf) / 1000n))
                                      .toUpperCase() + " UTC"
                                : "LOCAL WORKSPACE"}
                        </div>
                        <h1 id="overview" tabIndex={-1}>
                            {page}
                        </h1>
                    </div>
                    <span className="connection">
                        <i className={connected ? "online" : ""} />
                        {connectionLabel}
                    </span>
                </div>
                <CommandRegistry.Provider value={publish}>
                    {children}
                </CommandRegistry.Provider>
                <footer>
                    <span>
                        <Mark />
                        Horizon
                    </span>
                    {authenticated && (
                        <button onClick={onLogout}>
                            <LogOut />
                            End session
                        </button>
                    )}
                </footer>
            </main>
            {modal === "nav" && (
                <Modal title="Workspace" close={() => setModal("")}>
                    {nav}
                </Modal>
            )}
            {modal === "palette" && (
                <Modal title="Commands" close={() => setModal("")}>
                    <input
                        autoFocus
                        placeholder="Find a destination or action…"
                        aria-label="Find a command"
                        role="combobox"
                        aria-controls="commands"
                        aria-expanded
                        aria-activedescendant={
                            choices[active] ? "choice-" + active : undefined
                        }
                        value={query}
                        onChange={(e) => {
                            setQuery(e.target.value);
                            setActive(0);
                        }}
                        onKeyDown={(e) => {
                            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                                e.preventDefault();
                                setActive((i) =>
                                    Math.max(
                                        0,
                                        Math.min(
                                            choices.length - 1,
                                            i +
                                                (e.key === "ArrowDown"
                                                    ? 1
                                                    : -1),
                                        ),
                                    ),
                                );
                            }
                            if (e.key === "Enter" && choices[active]) {
                                e.preventDefault();
                                choose(choices[active].id);
                            }
                        }}
                    />
                    <div
                        id="commands"
                        role="listbox"
                        aria-label="Destinations and actions"
                    >
                        {choices.map((c, i) => (
                            <button
                                key={c.id}
                                id={"choice-" + i}
                                role="option"
                                aria-selected={i === active}
                                onClick={() => choose(c.id)}
                            >
                                <c.icon />
                                {c.label}
                                <ArrowUpRight />
                            </button>
                        ))}
                    </div>
                    {!choices.length && <p>No matching section.</p>}
                </Modal>
            )}
        </div>
    );
}
export function NewRun({ open }: { open: () => void }) {
    return (
        <section className="newrun">
            <div className="orbits" aria-hidden="true" />
            <span className="action-icon">
                <Command />
            </span>
            <h2>Create a run</h2>
            <p>
                Set a goal, an artifact target and the tools your run can use.
            </p>
            <Button onClick={open}>
                New run <ArrowUpRight />
            </Button>
        </section>
    );
}
