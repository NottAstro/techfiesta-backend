import { useParams } from 'react-router'
import { Link } from 'react-router'
import { RESULT_FILE_REF, getResultFile, listResultFiles, resultDownloadUrl } from '../../../api/sidequest'
import type { ResultFile } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { Report } from './ResultUpload'
import { LIMITATION_NOTICE } from './shared'

// Slice 4.8b (plan B.8): the stored result files of the sessions the signed-in staff member may see, each with
// its report and a download of the raw file as an attachment (FR-SQ-33). The file is never rendered here.

export function ResultFiles() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VIEW_RESULT_FILES') ? (
          <List canBind={can(role, 'BIND_RESULT_ROWS')} />
        ) : (
          <>
            <PageHeading>Result files</PageHeading>
            <p>You may upload results but not read stored files.</p>
          </>
        )
      }
    </NavGate>
  )
}

function List({ canBind }: { canBind: boolean }) {
  const files = useLoad(listResultFiles, [])
  return (
    <>
      <PageHeading>Result files</PageHeading>
      <p role="note">{LIMITATION_NOTICE}</p>
      {canBind && <p><Link to="/sidequest/results/unmatched">Unmatched rows</Link></p>}
      {files.state.kind === 'loading' && <Loading />}
      {files.state.kind === 'error' && <ErrorState message={files.state.message} onRetry={() => files.reload({ quiet: false })} />}
      {files.state.kind === 'ready' && files.state.data.results.length === 0 && <Empty>No result file has been uploaded.</Empty>}
      {files.state.kind === 'ready' && files.state.data.results.length > 0 && (
        <DataTable<ResultFile>
          caption="Uploaded result files"
          rowKey={(f) => f.ref}
          rows={files.state.data.results}
          columns={[
            { header: 'File', cell: (f) => <Link to={`/sidequest/results/file/${f.ref}`}>{f.ref}</Link> },
            { header: 'Session', cell: (f) => f.session_ref },
            { header: 'Uploaded', cell: (f) => f.uploaded_at },
            { header: 'Rows', cell: (f) => f.row_count },
            { header: 'Download', cell: (f) => <a href={resultDownloadUrl(f.ref)} download>Download {f.ref}</a> },
          ]}
        />
      )}
    </>
  )
}

export function ResultFileDetail() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VIEW_RESULT_FILES') ? (
          <Detail />
        ) : (
          <>
            <PageHeading>Result file</PageHeading>
            <p>You may upload results but not read stored files.</p>
          </>
        )
      }
    </NavGate>
  )
}

function Detail() {
  const { ref = '' } = useParams()
  const valid = RESULT_FILE_REF.test(ref)
  const report = useLoad(() => (valid ? getResultFile(ref) : Promise.reject(new Error('bad ref'))), [ref])
  return (
    <>
      <PageHeading>Result file</PageHeading>
      <p role="note">{LIMITATION_NOTICE}</p>
      {!valid && <Empty>There is no such result file.</Empty>}
      {valid && report.state.kind === 'loading' && <Loading />}
      {valid && report.state.kind === 'error' && <ErrorState message={report.state.message} onRetry={() => report.reload({ quiet: false })} />}
      {valid && report.state.kind === 'ready' && (
        <>
          <p><a href={resultDownloadUrl(ref)} download>Download the raw file</a></p>
          <Report report={report.state.data} />
        </>
      )}
    </>
  )
}
