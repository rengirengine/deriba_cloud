import { type ReactNode, useState } from "react";
import type { Company, Settings } from "./api";
import { CompanyChoice } from "./CompanyChoice";
import { CopyButton, Waiting } from "./parts";
import { usePolled } from "./usePolled";

/** The instructions on the overview of a company without Macs. */
export function AddFirstMacs({ companies }: { companies: Company[] }) {
  const [chosen, setChosen] = useState(companies[0]!.id);
  const company = companies.find(({ id }) => id === chosen);
  return (
    <>
      <CompanyChoice companies={companies} value={chosen} onChange={setChosen} />
      {company && !company.may.includes("macs") ? (
        <p>
          Before you can see problems and repairs on this page, an administrator has to add the first Mac of {company.name}.{" "}
          <a href={`/app/team/?company=${company.id}`}>View the administrators</a>
        </p>
      ) : (
        // The key prevents the link of the previous company from appearing below the new name.
        <MacsOfOne key={chosen} company={chosen} />
      )}
    </>
  );
}

function MacsOfOne({ company }: { company: number }) {
  const { document: settings, problem } = usePolled<Settings>(`/settings?company_id=${company}`, 60);
  if (!settings) return <Waiting problem={problem} />;
  return (
    <section className="flow" aria-labelledby="add">
      <h2 id="add">Add Macs to {settings.company.name}</h2>
      <AddMacs settings={settings} isMain />
    </section>
  );
}

interface AddMacsProps {
  settings: Settings;
  isMain: boolean;
  /** The options of the configuration profile. */
  children?: ReactNode;
}

export function AddMacs({ settings: { company, join, has_package }, isMain, children }: AddMacsProps) {
  return (
    <>
      <p>
        {has_package
          ? `Open this link on the Macs that you want to add, or send it to your employees. On the linked page, they can read how to install Deriba and which data ${company.name} can see.`
          : `Deriba is not available for download yet, but you can already send this link to your employees. On the linked page, they can read which data ${company.name} will see.`}
      </p>
      <pre>{join.link}</pre>
      <div className="buttons">
        <CopyButton key={join.link} label="Copy link" text={join.link} isMain={isMain} />
      </div>
      <h3>Device management</h3>
      <p>
        {has_package
          ? "To install Deriba without the help of your employees, upload the package and the configuration profile to Jamf, Intune, Iru, Mosyle or Fleet. Deriba reads the link of your company and the settings for repairs and tasks from the profile. After you have changed these settings, download the profile again and upload it to your device management."
          : "You can already upload the configuration profile to Jamf, Intune, Iru, Mosyle or Fleet. Deriba will read the link of your company and the settings for repairs and tasks from the profile. The package with the programs will be available as soon as the first version of Deriba is released."}
      </p>
      <div className="buttons">
        <a className="button" href={`/api/profile?company_id=${company.id}`}>
          Download profile
        </a>
        {has_package && (
          <a className="button" href="/downloads/Deriba.pkg">
            Download package
          </a>
        )}
      </div>
      {children}
      <h3>Terminal</h3>
      <p>
        To connect a Mac on which Deriba is already installed, enter this command in Terminal. It requires the password of an administrator
        of the Mac.
      </p>
      <pre>{join.command}</pre>
      <div className="buttons">
        <CopyButton key={join.command} label="Copy command" text={join.command} />
      </div>
    </>
  );
}
