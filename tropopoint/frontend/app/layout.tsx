import "./uswds.scss";
import "./globals.css";
import LowPowerSync from "../components/LowPowerSync";

// Page titles follow the digital.gov page-title standard: the unique part first, the site
// name last. Client views refine theirs with the loaded site and product (lib/page-title.ts).
export const metadata = {
  title: { default: "Plan view | Tropopoint", template: "%s | Tropopoint" },
  description: "NEXRAD Level II plan-position radar display with MRMS composite reflectivity, NWS warnings and watches, and SPC overlays.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><LowPowerSync />{children}</body></html>;
}
