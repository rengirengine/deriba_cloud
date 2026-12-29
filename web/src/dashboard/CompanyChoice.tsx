interface CompanyChoiceProps {
  companies: { id: number; name: string }[];
  value: number;
  onChange: (id: number) => void;
}

/** Appears only for people with several companies. */
export function CompanyChoice({ companies, value, onChange }: CompanyChoiceProps) {
  if (companies.length < 2) return null;
  return (
    <label className="field">
      Company
      <select value={value} onChange={(event) => onChange(Number(event.target.value))}>
        {companies.map((company) => (
          <option key={company.id} value={company.id}>
            {company.name}
          </option>
        ))}
      </select>
    </label>
  );
}
