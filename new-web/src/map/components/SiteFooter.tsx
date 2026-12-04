import { dataNote } from "../ui";

/** Data-source line plus the credits the data licences require. The MapLibre attribution
 *  strip lists only the sources of visible layers, so this line is the always-present credit. */
export default function SiteFooter({ source }: { source?: string }) {
  return (
    <footer className="grid justify-items-end gap-1 rounded-xs bg-storm-scrim px-2 py-1 backdrop-blur-md">
      {source && <p className={`${dataNote} !text-storm-text-secondary`}>{source}</p>}
      <p className={`${dataNote} !text-storm-text-secondary`}>
        Data: NOAA/NWS · NOAA MRMS · NOAA SPC · NOAA GOES · NASA GIBS (VIIRS) · Esri
      </p>
    </footer>
  );
}
