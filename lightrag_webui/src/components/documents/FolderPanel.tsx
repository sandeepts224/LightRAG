import { useCallback, useEffect, useState } from 'react'
import { cn } from '@/lib/utils'
import { FolderInfo, getDocumentFolders } from '@/api/lightrag'
import { FolderIcon, FolderOpenIcon, LayersIcon, RefreshCwIcon } from 'lucide-react'
import Button from '@/components/ui/Button'

interface FolderPanelProps {
  selectedFolder: string | null
  onFolderSelect: (folder: string | null) => void
  /** Called when the panel finishes refreshing so callers can react */
  onRefresh?: () => void
  className?: string
}

export default function FolderPanel({
  selectedFolder,
  onFolderSelect,
  onRefresh,
  className,
}: FolderPanelProps) {
  const [folders, setFolders] = useState<FolderInfo[]>([])
  const [totalDocs, setTotalDocs] = useState(0)
  const [isLoading, setIsLoading] = useState(false)

  const refresh = useCallback(async () => {
    setIsLoading(true)
    try {
      const data = await getDocumentFolders()
      setFolders(data.folders)
      // Total is sum of all folder counts (documents without a folder are not
      // included in any folder bucket)
      setTotalDocs(data.folders.reduce((sum, f) => sum + f.count, 0))
      onRefresh?.()
    } catch (err) {
      console.error('Error loading folders:', err)
    } finally {
      setIsLoading(false)
    }
  }, [onRefresh])

  useEffect(() => {
    refresh()
  }, [refresh])

  return (
    <div
      className={cn(
        'flex flex-col border-r border-border bg-background shrink-0 w-48',
        className,
      )}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-border">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Folders
        </span>
        <Button
          variant="ghost"
          size="icon"
          className="h-6 w-6"
          onClick={refresh}
          disabled={isLoading}
          tooltip="Refresh folders"
          side="right"
        >
          <RefreshCwIcon
            className={cn('h-3 w-3', isLoading && 'animate-spin')}
          />
        </Button>
      </div>

      {/* All Documents */}
      <button
        onClick={() => onFolderSelect(null)}
        className={cn(
          'flex items-center gap-2 px-3 py-2 text-sm text-left w-full transition-colors hover:bg-accent',
          selectedFolder === null
            ? 'bg-accent text-accent-foreground font-medium'
            : 'text-muted-foreground',
        )}
      >
        <LayersIcon className="h-4 w-4 shrink-0" />
        <span className="truncate flex-1">All Documents</span>
        {totalDocs > 0 && (
          <span className="text-xs text-muted-foreground ml-auto tabular-nums">
            {totalDocs}
          </span>
        )}
      </button>

      {/* Folder list */}
      <div className="flex-1 overflow-y-auto">
        {folders.length === 0 && !isLoading && (
          <p className="px-3 py-4 text-xs text-muted-foreground text-center">
            No folders yet.
            <br />
            Upload docs with a folder name to group them.
          </p>
        )}
        {folders.map((folder) => {
          const isSelected = selectedFolder === folder.name
          return (
            <button
              key={folder.name}
              onClick={() => onFolderSelect(isSelected ? null : folder.name)}
              className={cn(
                'flex items-center gap-2 px-3 py-2 text-sm text-left w-full transition-colors hover:bg-accent',
                isSelected
                  ? 'bg-accent text-accent-foreground font-medium'
                  : 'text-muted-foreground',
              )}
            >
              {isSelected ? (
                <FolderOpenIcon className="h-4 w-4 shrink-0 text-primary" />
              ) : (
                <FolderIcon className="h-4 w-4 shrink-0" />
              )}
              <span className="truncate flex-1" title={folder.name}>
                {folder.name}
              </span>
              <span className="text-xs text-muted-foreground ml-auto tabular-nums">
                {folder.count}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
