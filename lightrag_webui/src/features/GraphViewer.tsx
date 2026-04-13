import { useEffect, useState, useCallback, useMemo, useRef } from 'react'
// import { MiniMap } from '@react-sigma/minimap'
import { SigmaContainer, useRegisterEvents, useSigma } from '@react-sigma/core'
import { Settings as SigmaSettings } from 'sigma/settings'
import { GraphSearchOption, OptionItem } from '@react-sigma/graph-search'
import { EdgeArrowProgram, NodePointProgram, NodeCircleProgram } from 'sigma/rendering'
import { NodeBorderProgram } from '@sigma/node-border'
import { EdgeCurvedArrowProgram, createEdgeCurveProgram } from '@sigma/edge-curve'

import FocusOnNode from '@/components/graph/FocusOnNode'
import LayoutsControl from '@/components/graph/LayoutsControl'
import GraphControl from '@/components/graph/GraphControl'
// import ThemeToggle from '@/components/ThemeToggle'
import ZoomControl from '@/components/graph/ZoomControl'
import FullScreenControl from '@/components/graph/FullScreenControl'
import Settings from '@/components/graph/Settings'
import GraphSearch from '@/components/graph/GraphSearch'
import GraphLabels from '@/components/graph/GraphLabels'
import PropertiesView from '@/components/graph/PropertiesView'
import SettingsDisplay from '@/components/graph/SettingsDisplay'
import Legend from '@/components/graph/Legend'
import LegendButton from '@/components/graph/LegendButton'

import { useSettingsStore } from '@/stores/settings'
import { useGraphStore } from '@/stores/graph'
import { labelColorDarkTheme, labelColorLightTheme } from '@/lib/constants'
import { getDocumentFolders, getFolderGraphLabels, FolderInfo } from '@/api/lightrag'
import { cn } from '@/lib/utils'
import { FolderIcon, XIcon, ChevronDownIcon } from 'lucide-react'

import '@react-sigma/core/lib/style.css'
import '@react-sigma/graph-search/lib/style.css'

// Function to create sigma settings based on theme
const createSigmaSettings = (isDarkTheme: boolean): Partial<SigmaSettings> => ({
  allowInvalidContainer: true,
  defaultNodeType: 'default',
  defaultEdgeType: 'curvedNoArrow',
  renderEdgeLabels: false,
  edgeProgramClasses: {
    arrow: EdgeArrowProgram,
    curvedArrow: EdgeCurvedArrowProgram,
    curvedNoArrow: createEdgeCurveProgram()
  },
  nodeProgramClasses: {
    default: NodeBorderProgram,
    circel: NodeCircleProgram,
    point: NodePointProgram
  },
  labelGridCellSize: 60,
  labelRenderedSizeThreshold: 12,
  enableEdgeEvents: true,
  labelColor: {
    color: isDarkTheme ? labelColorDarkTheme : labelColorLightTheme,
    attribute: 'labelColor'
  },
  edgeLabelColor: {
    color: isDarkTheme ? labelColorDarkTheme : labelColorLightTheme,
    attribute: 'labelColor'
  },
  edgeLabelSize: 8,
  labelSize: 12
  // minEdgeThickness: 2
  // labelFont: 'Lato, sans-serif'
})

const GraphEvents = () => {
  const registerEvents = useRegisterEvents()
  const sigma = useSigma()
  const [draggedNode, setDraggedNode] = useState<string | null>(null)

  useEffect(() => {
    // Register the events
    registerEvents({
      downNode: (e) => {
        setDraggedNode(e.node)
        sigma.getGraph().setNodeAttribute(e.node, 'highlighted', true)
      },
      // On mouse move, if the drag mode is enabled, we change the position of the draggedNode
      mousemovebody: (e) => {
        if (!draggedNode) return
        // Get new position of node
        const pos = sigma.viewportToGraph(e)
        sigma.getGraph().setNodeAttribute(draggedNode, 'x', pos.x)
        sigma.getGraph().setNodeAttribute(draggedNode, 'y', pos.y)

        // Prevent sigma to move camera:
        e.preventSigmaDefault()
        e.original.preventDefault()
        e.original.stopPropagation()
      },
      // On mouse up, we reset the autoscale and the dragging mode
      mouseup: () => {
        if (draggedNode) {
          setDraggedNode(null)
          sigma.getGraph().removeNodeAttribute(draggedNode, 'highlighted')
        }
      },
      // Disable the autoscale at the first down interaction
      mousedown: (e) => {
        // Only set custom BBox if it's a drag operation (mouse button is pressed)
        const mouseEvent = e.original as MouseEvent;
        if (mouseEvent.buttons !== 0 && !sigma.getCustomBBox()) {
          sigma.setCustomBBox(sigma.getBBox())
        }
      }
    })
  }, [registerEvents, sigma, draggedNode])

  return null
}

const GraphViewer = () => {
  const sigmaRef = useRef<any>(null)
  const prevTheme = useRef<string>('')

  const selectedNode = useGraphStore.use.selectedNode()
  const focusedNode = useGraphStore.use.focusedNode()
  const moveToSelectedNode = useGraphStore.use.moveToSelectedNode()
  const isFetching = useGraphStore.use.isFetching()

  const showPropertyPanel = useSettingsStore.use.showPropertyPanel()
  const showNodeSearchBar = useSettingsStore.use.showNodeSearchBar()
  const enableNodeDrag = useSettingsStore.use.enableNodeDrag()
  const showLegend = useSettingsStore.use.showLegend()
  const theme = useSettingsStore.use.theme()

  const [isThemeSwitching, setIsThemeSwitching] = useState(false)

  // Memoize sigma settings to prevent unnecessary re-creation
  const memoizedSigmaSettings = useMemo(() => {
    const isDarkTheme = theme === 'dark'
    return createSigmaSettings(isDarkTheme)
  }, [theme])

  // Detect theme changes and briefly show a loading overlay to avoid flash of
  // unstyled content. setState is inside setTimeout (async), not synchronously
  // in the effect body, so react-hooks/set-state-in-effect is not triggered.
  useEffect(() => {
    const isThemeChange = prevTheme.current && prevTheme.current !== theme
    if (isThemeChange) {
      console.log('Theme switching detected:', prevTheme.current, '->', theme)
      prevTheme.current = theme

      const switchTimer = setTimeout(() => setIsThemeSwitching(true), 0)
      const timer = setTimeout(() => {
        setIsThemeSwitching(false)
        console.log('Theme switching completed')
      }, 150)

      return () => {
        clearTimeout(switchTimer)
        clearTimeout(timer)
      }
    }
    prevTheme.current = theme
    console.log('Initialized sigma settings for theme:', theme)
  }, [theme])

  // Clean up sigma instance when component unmounts
  useEffect(() => {
    return () => {
      // TAB is mount twice in vite dev mode, this is a workaround

      const sigma = useGraphStore.getState().sigmaInstance;
      if (sigma) {
        try {
          // Destroy sigma，and clear WebGL context
          sigma.kill();
          useGraphStore.getState().setSigmaInstance(null);
          console.log('Cleared sigma instance on Graphviewer unmount');
        } catch (error) {
          console.error('Error cleaning up sigma instance:', error);
        }
      }
    };
  }, []);

  // Note: There was a useLayoutEffect hook here to set up the sigma instance and graph data,
  // but testing showed it wasn't executing or having any effect, while the backup mechanism
  // in GraphControl was sufficient. This code was removed to simplify implementation

  // ── Folder filter state ────────────────────────────────────────────────────
  const [folders, setFolders] = useState<FolderInfo[]>([])
  const [selectedFolder, setSelectedFolder] = useState<string | null>(null)
  const [folderLabels, setFolderLabels] = useState<string[]>([])
  const [isFolderLoading, setIsFolderLoading] = useState(false)
  const [showFolderDropdown, setShowFolderDropdown] = useState(false)

  // Load folder list once
  useEffect(() => {
    getDocumentFolders()
      .then((data) => setFolders(data.folders))
      .catch(() => {/* non-critical */})
  }, [])

  // When folder changes, load its entity labels
  useEffect(() => {
    if (!selectedFolder) {
      setFolderLabels([])
      return
    }
    setIsFolderLoading(true)
    getFolderGraphLabels(selectedFolder)
      .then(setFolderLabels)
      .catch(() => setFolderLabels([]))
      .finally(() => setIsFolderLoading(false))
  }, [selectedFolder])

  const handleFolderLabelClick = useCallback((label: string) => {
    // Load this label into the graph viewer
    useSettingsStore.getState().setQueryLabel(label)
  }, [])
  // ── End folder filter ──────────────────────────────────────────────────────

  const onSearchFocus = useCallback((value: GraphSearchOption | null) => {
    if (value === null) useGraphStore.getState().setFocusedNode(null)
    else if (value.type === 'nodes') useGraphStore.getState().setFocusedNode(value.id)
  }, [])

  const onSearchSelect = useCallback((value: GraphSearchOption | null) => {
    if (value === null) {
      useGraphStore.getState().setSelectedNode(null)
    } else if (value.type === 'nodes') {
      useGraphStore.getState().setSelectedNode(value.id, true)
    }
  }, [])

  const autoFocusedNode = useMemo(() => focusedNode ?? selectedNode, [focusedNode, selectedNode])
  const searchInitSelectedNode = useMemo(
    (): OptionItem | null => (selectedNode ? { type: 'nodes', id: selectedNode } : null),
    [selectedNode]
  )

  // Always render SigmaContainer but control its visibility with CSS
  return (
    <div className="relative h-full w-full overflow-hidden">
      <SigmaContainer
        settings={memoizedSigmaSettings}
        className="!bg-background !size-full overflow-hidden"
        ref={sigmaRef}
      >
        <GraphControl />

        {enableNodeDrag && <GraphEvents />}

        <FocusOnNode node={autoFocusedNode} move={moveToSelectedNode} />

        <div className="absolute top-2 left-2 flex flex-col items-start gap-2">
          <div className="flex items-start gap-2">
            <GraphLabels />
            {showNodeSearchBar && !isThemeSwitching && (
              <GraphSearch
                value={searchInitSelectedNode}
                onFocus={onSearchFocus}
                onChange={onSearchSelect}
              />
            )}
          </div>

          {/* Folder filter – scopes the graph to entities from a specific folder */}
          {folders.length > 0 && (
            <div className="relative">
              <button
                onClick={() => setShowFolderDropdown((v) => !v)}
                className={cn(
                  'flex items-center gap-1.5 rounded-md border bg-background/90 px-2.5 py-1.5 text-xs shadow-sm backdrop-blur-sm transition-colors hover:bg-accent',
                  selectedFolder && 'border-primary text-primary',
                )}
              >
                <FolderIcon className="h-3.5 w-3.5" />
                <span>{selectedFolder ?? 'Filter by folder'}</span>
                {selectedFolder ? (
                  <XIcon
                    className="h-3 w-3 ml-0.5 hover:text-destructive"
                    onClick={(e) => {
                      e.stopPropagation()
                      setSelectedFolder(null)
                      setShowFolderDropdown(false)
                    }}
                  />
                ) : (
                  <ChevronDownIcon className="h-3 w-3" />
                )}
              </button>

              {showFolderDropdown && (
                <div className="absolute top-full mt-1 left-0 z-50 rounded-md border bg-background shadow-md min-w-[180px] max-h-52 overflow-y-auto">
                  {folders.map((f) => (
                    <button
                      key={f.name}
                      onClick={() => {
                        setSelectedFolder(f.name)
                        setShowFolderDropdown(false)
                      }}
                      className={cn(
                        'flex items-center justify-between w-full px-3 py-1.5 text-xs hover:bg-accent text-left',
                        selectedFolder === f.name && 'bg-accent font-medium',
                      )}
                    >
                      <span className="truncate">{f.name}</span>
                      <span className="text-muted-foreground ml-2 tabular-nums">{f.count}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Entity labels for the selected folder */}
          {selectedFolder && (
            <div className="rounded-md border bg-background/90 shadow-sm backdrop-blur-sm p-2 max-w-xs">
              <p className="text-xs font-medium text-muted-foreground mb-1.5">
                {isFolderLoading
                  ? 'Loading entities…'
                  : `${folderLabels.length} entities in "${selectedFolder}"`}
              </p>
              {!isFolderLoading && folderLabels.length > 0 && (
                <div className="flex flex-wrap gap-1 max-h-32 overflow-y-auto">
                  {folderLabels.slice(0, 60).map((label) => (
                    <button
                      key={label}
                      onClick={() => handleFolderLabelClick(label)}
                      className="rounded-full bg-muted px-2 py-0.5 text-xs hover:bg-primary hover:text-primary-foreground transition-colors truncate max-w-[140px]"
                      title={label}
                    >
                      {label}
                    </button>
                  ))}
                  {folderLabels.length > 60 && (
                    <span className="text-xs text-muted-foreground self-center">
                      +{folderLabels.length - 60} more
                    </span>
                  )}
                </div>
              )}
              {!isFolderLoading && folderLabels.length === 0 && (
                <p className="text-xs text-muted-foreground">No graph entities found for this folder.</p>
              )}
            </div>
          )}
        </div>

        <div className="bg-background/60 absolute bottom-2 left-2 flex flex-col rounded-xl border-2 backdrop-blur-lg">
          <LayoutsControl />
          <ZoomControl />
          <FullScreenControl />
          <LegendButton />
          <Settings />
          {/* <ThemeToggle /> */}
        </div>

        {showPropertyPanel && (
          <div className="absolute top-2 right-2 z-10">
            <PropertiesView />
          </div>
        )}

        {showLegend && (
          <div className="absolute bottom-10 right-2 z-0">
            <Legend className="bg-background/60 backdrop-blur-lg" />
          </div>
        )}

        {/* <div className="absolute bottom-2 right-2 flex flex-col rounded-xl border-2">
          <MiniMap width="100px" height="100px" />
        </div> */}

        <SettingsDisplay />
      </SigmaContainer>

      {/* Loading overlay - shown when data is loading or theme is switching */}
      {(isFetching || isThemeSwitching) && (
        <div className="absolute inset-0 flex items-center justify-center bg-background/80 z-10">
          <div className="text-center">
            <div className="mb-2 h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent mx-auto"></div>
            <p>{isThemeSwitching ? 'Switching Theme...' : 'Loading Graph Data...'}</p>
          </div>
        </div>
      )}
    </div>
  )
}

export default GraphViewer
