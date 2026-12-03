import "./styles.css";
import type { Metadata } from "next";
export const metadata: Metadata = {
    title: "Overview · Horizon",
    description: "Local agent execution dashboard",
};
export default function Layout({ children }: { children: React.ReactNode }) {
    return (
        <html lang="en">
            <body>{children}</body>
        </html>
    );
}
