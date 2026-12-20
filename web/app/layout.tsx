import "./style.css";
export const metadata = {
  title: "Ledgerleaf • Invoice review",
  description: "Review synthetic invoices against their sources.",
};
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
